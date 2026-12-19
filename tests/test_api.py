import os
import tempfile
from pathlib import Path

import pytest

from backend.app import create_app
from backend.models import db, Product, Order, Customer, Supplier


@pytest.fixture()
def client():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///" + path.replace("\\", "/"),
        "CORS_ORIGINS": ["http://localhost:5173", "http://127.0.0.1:5173"],
    })
    with app.app_context():
        db.drop_all()
        db.create_all()
    with app.test_client() as test_client:
        setup = test_client.post("/api/auth/setup", json={
            "username": "testadmin",
            "password": "Test-Only-Password-123!",
        })
        assert setup.status_code == 201
        yield test_client
    with app.app_context():
        db.session.remove()
        db.drop_all()
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json["status"] == "ok"
    assert response.json["data_loaded"] is False


def test_empty_dashboard_and_diagnostics(client):
    dashboard = client.get("/api/dashboard").json
    assert dashboard["kpis"]["total_order_lines"] == 0
    assert dashboard["kpis"]["total_orders"] == 0
    diagnostics = client.get("/api/diagnostics/data").json
    assert diagnostics["order_lines"] == 0


def test_product_crud(client):
    response = client.post("/api/products", json={"name": "Test widget", "stock_quantity": 5, "unit_price": 12})
    assert response.status_code == 201
    product_id = response.json["id"]
    assert client.get("/api/products").json[0]["stock_status"] == "Low Stock"
    assert client.put(f"/api/products/{product_id}", json={"stock_quantity": 0}).json["stock_status"] == "Out of Stock"
    assert client.delete(f"/api/products/{product_id}").json["deleted"] is True


def test_inventory_movement(client):
    product = client.post("/api/products", json={"name": "Stock item", "stock_quantity": 10, "unit_price": 5}).json
    response = client.post("/api/inventory/movements", json={"product_id": product["id"], "type": "OUT", "quantity": 3})
    assert response.status_code == 201
    assert response.json["product"]["stock_quantity"] == 7
    assert len(client.get("/api/inventory/movements").json) == 1


def test_supplier_purchase_order_receipt(client):
    supplier = client.post("/api/suppliers", json={"name": "Test supplier", "is_demo": False}).json
    product = client.post("/api/products", json={"name": "PO product", "stock_quantity": 4, "unit_price": 2}).json
    purchase_order = client.post("/api/purchase-orders", json={"supplier_id": supplier["id"], "product_id": product["id"], "quantity": 6, "unit_cost": 1.5})
    assert purchase_order.status_code == 201
    received = client.put(f"/api/purchase-orders/{purchase_order.json['id']}", json={"status": "Received"})
    assert received.status_code == 200
    updated = client.get("/api/products").json
    assert next(item for item in updated if item["id"] == product["id"])["stock_quantity"] == 10
    assert client.put(f"/api/purchase-orders/{purchase_order.json['id']}", json={"status": "Approved"}).status_code == 409


def test_customer_and_order_details(client):
    with client.application.app_context():
        customer = Customer(customer_key="a" * 64, segment="Consumer", order_count=1, total_sales=19.5)
        db.session.add(customer)
        db.session.add(Order(dataset_order_id=123, product_name="Test product", quantity=1, sales=19.5,
                            order_status="COMPLETE", delivery_status="Shipping on time", customer_key="a" * 64))
        db.session.commit()
    assert client.get("/api/customers").json[0]["customer_id"] == "C-" + "A" * 10
    detail = client.get("/api/orders/123").json
    assert detail["order_status"] == "COMPLETE"
    assert detail["total_sales"] == 19.5


def test_documents_empty_and_reports(client):
    assert client.get("/api/documents").json == []
    assert client.get("/api/reports/orders.csv").status_code == 200


def test_chat_missing_key(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    response = client.post("/api/chat", json={"message": "hello"})
    # Without a Gemini key the chatbot falls back to answers from local app data.
    assert response.status_code == 200
    body = response.get_json()
    assert body["answer"] and "GEMINI_API_KEY" in body["warning"]


def test_bundled_dataco_sample_import_and_reimport(client):
    from backend.services import import_dataco

    sample = Path(__file__).resolve().parents[1] / "backend" / "data" / "LogFob_DataCo_Sample.zip"
    with client.application.app_context():
        first = import_dataco(str(sample))
        assert first["rows_imported"] == 5000
        assert first["products"] == 80
        second = import_dataco(str(sample))
        assert second["rows_imported"] == 5000

    diagnostics = client.get("/api/diagnostics/data").json
    assert diagnostics["order_lines"] == 5000
    assert diagnostics["historical_products"] == 80
    assert diagnostics["pseudonymous_customers"] == 3486
    dashboard = client.get("/api/dashboard").json
    assert dashboard["kpis"]["total_order_lines"] == 5000
    assert dashboard["kpis"]["total_orders"] > 0
    assert dashboard["monthly_sales"]


def test_authentication_setup_login_logout_and_protected_routes(client):
    # Existing first-run setup is closed once an administrator exists.
    assert client.post("/api/auth/setup", json={
        "username": "secondadmin", "password": "Another-Password-123!"
    }).status_code == 409
    assert client.get("/api/auth/me").status_code == 200
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/products").status_code == 401
    assert client.post("/api/auth/login", json={
        "username": "testadmin", "password": "wrong-password"
    }).status_code == 401
    assert client.post("/api/auth/login", json={
        "username": "testadmin", "password": "Test-Only-Password-123!"
    }).status_code == 200
    assert client.get("/api/products").status_code == 200


def test_shipment_search_and_detail(client):
    with client.application.app_context():
        db.session.add(Order(
            dataset_order_id=5042, product_name="Wireless mouse", category="Electronics",
            quantity=2, sales=29.98, shipping_mode="Standard Class",
            delivery_status="Shipping on time", order_status="COMPLETE",
            destination_country="United States", destination_region="West",
            late_delivery_risk=0,
        ))
        db.session.commit()
    result = client.get("/api/shipments?search=%235042")
    assert result.status_code == 200
    assert result.json and result.json[0]["id"] == 5042
    detail = client.get("/api/shipments/5042")
    assert detail.status_code == 200
    assert detail.json["shipping_mode"] == "Standard Class"
    assert detail.json["line_count"] == 1


def test_supplier_search_covers_contact_and_supplier_code(client):
    with client.application.app_context():
        db.session.add(Supplier(
            supplier_code="DEMO-SEARCH-1", name="Northstar Freight",
            contact_name="Asha Sample", email="asha@example.invalid",
            phone="000-000-0000", category="Transport", location="Chennai",
            status="Active", performance_score=90, is_demo=True,
        ))
        db.session.commit()
    assert client.get("/api/suppliers?search=Northstar").json[0]["name"] == "Northstar Freight"
    assert client.get("/api/suppliers?search=asha@example.invalid").json[0]["name"] == "Northstar Freight"


def test_local_chat_overview_with_no_data_has_no_none_text(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    body = client.post("/api/chat", json={"message": "hello"}).get_json()
    assert "None%" not in body["answer"]
