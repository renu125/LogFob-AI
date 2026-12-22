from sqlalchemy import inspect, text

COLUMNS = {
    "user": {"email": "VARCHAR(255)", "google_sub": "VARCHAR(255)"},
    "product": {"is_demo": "BOOLEAN NOT NULL DEFAULT FALSE", "warehouse_id": "VARCHAR(60)", "stock_updated_at": "TIMESTAMP"},
    "order": {"customer_key": "VARCHAR(64)", "order_status": "VARCHAR(80)",
              "destination_country": "VARCHAR(120)", "destination_region": "VARCHAR(120)"},
}

def _run(db, statement):
    with db.engine.begin() as conn:
        conn.execute(text(statement))

def init_database(db):
    """Create tables, then apply safe additive migrations for older databases."""
    db.create_all()
    for table, columns in COLUMNS.items():
        existing = {c["name"] for c in inspect(db.engine).get_columns(table)}
        for name, definition in columns.items():
            if name not in existing:
                _run(db, f'ALTER TABLE "{table}" ADD COLUMN {name} {definition}')
    for column in ("email", "google_sub"):
        _run(db, f'CREATE UNIQUE INDEX IF NOT EXISTS ux_user_{column} ON "user" ({column})')
