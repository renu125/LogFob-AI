"""Startup tests for the Vercel entrypoint (`backend` service root, entrypoint `app:app`).

Vercel does not import `backend.app`; it runs with the working directory / sys.path set to
`backend/` and imports the top-level module `app`. These tests reproduce exactly that context in
a fresh interpreter (so they are not influenced by pytest's own `backend.*` imports), and also
guard the source so a bare relative import cannot be re-introduced.
"""
import ast
import os
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"


def _run(code, cwd, extra_env=None):
    """Run `code` in a clean interpreter. PYTHONPATH is cleared so the repo root is NOT importable."""
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "DATABASE_URL"}}
    env.update({
        "DATABASE_URL": "sqlite:///" + db_path.replace("\\", "/"),
        "SECRET_KEY": "test-secret",
        "VERCEL": "1",
    })
    env.update(extra_env or {})
    try:
        return subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=str(cwd), env=env,
                              capture_output=True, text=True, timeout=180)
    finally:
        os.unlink(db_path)


def test_import_app_as_vercel_entrypoint():
    """`import app` with backend/ as cwd -> `app:app` must resolve to a working Flask app."""
    result = _run("""
        import app as entry
        from flask import Flask
        assert entry.__name__ == "app" and not entry.__package__, (entry.__name__, entry.__package__)
        assert isinstance(entry.app, Flask)
        client = entry.app.test_client()
        health = client.get("/api/health")
        assert health.status_code == 200, health.status_code
        assert client.get("/api/auth/status").status_code == 200
        assert client.get("/api/orders").status_code == 401  # auth guard is intact
        print("VERCEL_ENTRYPOINT_OK")
    """, cwd=BACKEND_DIR)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "VERCEL_ENTRYPOINT_OK" in result.stdout


def test_import_app_by_file_path_from_another_cwd():
    """Loaders that import by file path from a different cwd must work too (backend/ not on sys.path)."""
    result = _run(f"""
        import importlib.util, sys
        spec = importlib.util.spec_from_file_location("app", r"{BACKEND_DIR / 'app.py'}")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["app"] = mod
        spec.loader.exec_module(mod)
        assert mod.app.test_client().get("/api/health").status_code == 200
        print("VERCEL_PATH_IMPORT_OK")
    """, cwd=tempfile.gettempdir())
    assert result.returncode == 0, result.stdout + result.stderr
    assert "VERCEL_PATH_IMPORT_OK" in result.stdout


def test_lazy_sibling_imports_work_in_top_level_mode():
    """rag/services/ml are imported lazily inside request handlers; they must resolve as top-level modules."""
    result = _run("""
        import app as entry
        rag = entry._sibling("rag")
        assert callable(rag.store_document) and callable(rag.retrieve) and callable(rag.delete_document)
        assert callable(entry._sibling("services").local_assistant_answer)
        with entry.app.app_context():
            # 'forecast' takes the lazy `ml` import inside services.local_assistant_answer.
            answer = entry._sibling("services").local_assistant_answer("forecast demand next month")
            assert isinstance(answer, str) and answer
        assert entry._upload_folder(entry.app).is_dir()
        print("VERCEL_LAZY_IMPORTS_OK")
    """, cwd=BACKEND_DIR)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "VERCEL_LAZY_IMPORTS_OK" in result.stdout


def test_postgres_urls_use_installed_psycopg_driver():
    result = _run("""
        import importlib, os
        for given in ("postgres://u:p@h/db", "postgresql://u:p@h/db"):
            os.environ["DATABASE_URL"] = given
            import config
            importlib.reload(config)
            assert config.Config.SQLALCHEMY_DATABASE_URI == "postgresql+psycopg://u:p@h/db", config.Config.SQLALCHEMY_DATABASE_URI
        print("DB_URL_OK")
    """, cwd=BACKEND_DIR)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "DB_URL_OK" in result.stdout


def _relative_imports_outside_package_guard(path):
    """Yield (line, source) for relative imports that are not inside an `if __package__:` body."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def guarded(node):
        child, parent = node, parents.get(node)
        while parent is not None:
            if (isinstance(parent, ast.If) and isinstance(parent.test, ast.Name)
                    and parent.test.id == "__package__" and child in parent.body):
                return True
            child, parent = parent, parents.get(parent)
        return False

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level > 0 and not guarded(node):
            yield node.lineno, ast.unparse(node)


@pytest.mark.parametrize("module", sorted(p.name for p in BACKEND_DIR.glob("*.py")))
def test_no_unguarded_relative_imports(module):
    offenders = list(_relative_imports_outside_package_guard(BACKEND_DIR / module))
    assert not offenders, (
        f"backend/{module} has relative imports that fail when Vercel imports it as top-level "
        f"`app:app`; wrap them in `if __package__:` with a top-level fallback: {offenders}"
    )
