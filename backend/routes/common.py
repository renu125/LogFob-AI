import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from flask import jsonify, request, session, current_app
from sqlalchemy import or_
import importlib

_ROOT = __package__.rpartition(".")[0]  # "backend", or "" when run top-level (Vercel)

def sibling(name):
    return importlib.import_module(f"{_ROOT}.{name}" if _ROOT else name)

_models = sibling("models")
db, User, Product, Order = _models.db, _models.User, _models.Product, _models.Order
StockMovement, Supplier, PurchaseOrder = _models.StockMovement, _models.Supplier, _models.PurchaseOrder
Customer, Document = _models.Customer, _models.Document
_services, _ml = sibling("services"), sibling("ml")
dashboard_data, assistant_context = _services.dashboard_data, _services.assistant_context
train_delivery_models, demand_forecast = _ml.train_delivery_models, _ml.demand_forecast

def error(message, status):
    return jsonify({"error": message}), status

def body():
    return request.get_json(silent=True) or {}

def current_user():
    uid = session.get("user_id")
    return db.session.get(User, uid) if uid else None

def user_json(user):
    return {"id": user.id, "username": user.username, "role": user.role}

def start_session(user):
    session.clear()
    session.permanent = True
    session["user_id"] = user.id

def iso(value):
    return value.isoformat() if value else None

def customer_code(key):
    return "C-" + key[:10].upper()

def order_rows(order_id):
    return Order.query.filter_by(dataset_order_id=order_id).order_by(Order.id).all()

def match_orders(query, term):
    like = f"%{term}%"
    columns = (Order.product_name, Order.dataset_order_id.cast(db.String), Order.order_status,
               Order.delivery_status, Order.shipping_mode, Order.destination_country, Order.destination_region)
    return query.filter(or_(*(c.ilike(like) for c in columns)))

def _date_arg(name):
    value=request.args.get(name)
    if not value: return None
    try:
        parsed=datetime.strptime(value,"%Y-%m-%d")
        return parsed+timedelta(days=1) if name=="end" else parsed
    except ValueError: raise ValueError(f"{name} must use YYYY-MM-DD.")

def _product_json(p):
    status="Unknown" if p.stock_quantity is None else ("Out of Stock" if p.stock_quantity<=0 else ("Low Stock" if p.stock_quantity <= (p.reorder_level or 10) else "In Stock"))
    return {"id":p.id,"name":p.name,"category":p.category,"unit_price":p.unit_price,"stock_quantity":p.stock_quantity,
            "reorder_level":p.reorder_level,"stock_status":status,"historical_dataset":p.dataset_product_id is not None,"is_demo":bool(p.is_demo),"warehouse_id":p.warehouse_id,"stock_updated_at":iso(p.stock_updated_at)}

def _supplier_json(s):
    return {"id":s.id,"supplier_code":s.supplier_code,"name":s.name,"contact_name":s.contact_name,"email":s.email,
            "phone":s.phone,"category":s.category,"location":s.location,"status":s.status,
            "performance_score":s.performance_score,"is_demo":s.is_demo}

def _order_json(o):
    return {"id":o.dataset_order_id,"product":o.product_name,"category":o.category,"quantity":o.quantity,"sales":o.sales,
            "shipping_mode":o.shipping_mode,"order_date":iso(o.order_date),
            "scheduled_days":o.scheduled_days,"delivery_status":o.delivery_status,"order_status":o.order_status,"destination_country":o.destination_country,"destination_region":o.destination_region,"customer_id":(customer_code(o.customer_key)) if o.customer_key else None,"late_delivery_risk":o.late_delivery_risk}

def _upload_folder(app=None):
    app = app or current_app
    """Directory for uploaded documents.

    Vercel's deployment filesystem is read-only; only the temp directory is writable
    (and it is ephemeral - Qdrant remains the persistent document index). Everywhere
    else the existing backend/uploads folder is kept.
    """
    if os.getenv("VERCEL"):
        folder = Path(tempfile.gettempdir()) / "logfob_uploads"
    else:
        folder = Path(app.root_path) / "uploads"
    folder.mkdir(parents=True, exist_ok=True)
    return folder

def _google_setting(name):
    """Read a Google setting; treat .env.example placeholders as 'not set'."""
    value = (os.getenv(name) or "").strip().strip("\"'")
    return "" if value.lower().startswith("your-") else value
