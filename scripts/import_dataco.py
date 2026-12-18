import argparse
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.app import app
from backend.services import import_dataco


def main():
    parser = argparse.ArgumentParser(description="Import DataCo historical supply-chain records.")
    parser.add_argument(
        "--archive",
        default=os.getenv("DATACO_ZIP", str(PROJECT_ROOT / "backend" / "data" / "LogFob_DataCo_Sample.zip")),
        help="Path to a DataCo ZIP archive or CSV file. Defaults to the bundled 5,000-row sample.",
    )
    args = parser.parse_args()
    source = Path(args.archive).expanduser()
    if not source.is_absolute():
        source = PROJECT_ROOT / source
    source = source.resolve()
    with app.app_context():
        result = import_dataco(str(source))
        print({**result, "source": str(source), "database": str(app.config["SQLALCHEMY_DATABASE_URI"])})


if __name__ == "__main__":
    main()
