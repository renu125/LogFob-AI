import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.app import app
from backend.services import import_demo_inventory, import_demo_suppliers


def main():
    inventory_path = PROJECT_ROOT / "data" / "demo_inventory.csv"
    suppliers_path = PROJECT_ROOT / "data" / "demo_suppliers.csv"
    with app.app_context():
        inventory_added = import_demo_inventory(inventory_path)
        suppliers_added = import_demo_suppliers(suppliers_path)
        print({
            "demo_inventory_products_added": inventory_added,
            "demo_suppliers_added": suppliers_added,
            "note": "All inserted records are synthetic DEMO data.",
        })


if __name__ == "__main__":
    main()
