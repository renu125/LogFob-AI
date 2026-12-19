from datetime import datetime
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    dataset_product_id = db.Column(db.Integer, unique=True, nullable=True)
    name = db.Column(db.String(220), nullable=False)
    category = db.Column(db.String(120), nullable=True)
    unit_price = db.Column(db.Float, nullable=False, default=0)
    stock_quantity = db.Column(db.Integer, nullable=True)  # NULL = unknown, never inferred from historical sales
    reorder_level = db.Column(db.Integer, nullable=True, default=10)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_demo = db.Column(db.Boolean, nullable=False, default=False)
    warehouse_id = db.Column(db.String(60))
    stock_updated_at = db.Column(db.DateTime)

class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    dataset_order_id = db.Column(db.Integer, index=True, nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=True)
    product_name = db.Column(db.String(220))
    category = db.Column(db.String(120))
    quantity = db.Column(db.Integer, default=0)
    sales = db.Column(db.Float, default=0)
    order_date = db.Column(db.DateTime, index=True)
    scheduled_days = db.Column(db.Integer)
    shipping_mode = db.Column(db.String(80))
    delivery_status = db.Column(db.String(80))
    order_status = db.Column(db.String(80))
    destination_country = db.Column(db.String(120))
    destination_region = db.Column(db.String(120))
    late_delivery_risk = db.Column(db.Integer)
    market = db.Column(db.String(100))
    department = db.Column(db.String(100))
    customer_key = db.Column(db.String(64), db.ForeignKey("customer.customer_key"), nullable=True, index=True)
    __table_args__ = (db.Index("ix_order_product_date", "product_name", "order_date"),)

class StockMovement(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False, index=True)
    movement_type = db.Column(db.String(12), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    reference = db.Column(db.String(120))
    notes = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    product = db.relationship("Product")

class Supplier(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    supplier_code = db.Column(db.String(40), unique=True, nullable=False)
    name = db.Column(db.String(180), nullable=False)
    contact_name = db.Column(db.String(120))
    email = db.Column(db.String(180))
    phone = db.Column(db.String(50))
    category = db.Column(db.String(120))
    location = db.Column(db.String(180))
    status = db.Column(db.String(30), default="Active")
    performance_score = db.Column(db.Float)
    is_demo = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class PurchaseOrder(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    po_number = db.Column(db.String(50), unique=True, nullable=False)
    supplier_id = db.Column(db.Integer, db.ForeignKey("supplier.id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"))
    quantity = db.Column(db.Integer, nullable=False)
    unit_cost = db.Column(db.Float, nullable=False, default=0)
    status = db.Column(db.String(30), default="Draft")
    expected_date = db.Column(db.Date)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    supplier = db.relationship("Supplier")
    product = db.relationship("Product")

class Customer(db.Model):
    # A one-way pseudonym derived from the dataset's customer key; no direct PII is stored.
    customer_key = db.Column(db.String(64), primary_key=True)
    segment = db.Column(db.String(80))
    order_count = db.Column(db.Integer, default=0)
    total_sales = db.Column(db.Float, default=0)
    last_order_date = db.Column(db.DateTime)

class Document(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(255), nullable=False)
    stored_name = db.Column(db.String(255), nullable=False, unique=True)
    sha256 = db.Column(db.String(64), nullable=False, unique=True)
    file_size = db.Column(db.Integer, nullable=False)
    chunk_count = db.Column(db.Integer, default=0)
    status = db.Column(db.String(30), default="Indexed")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class User(db.Model):
    """Local application account. Passwords are stored as Werkzeug hashes."""
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=True, index=True)
    google_sub = db.Column(db.String(255), unique=True, nullable=True, index=True)
    role = db.Column(db.String(30), nullable=False, default="admin")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    last_login_at = db.Column(db.DateTime)
