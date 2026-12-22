import os
from flask import Blueprint, jsonify
from sqlalchemy import func
from .common import db, Product, Order, Supplier, Customer, _google_setting

bp = Blueprint("system", __name__)

@bp.get("/api/health")
def health():
    try:
        db.session.execute(db.select(1))
        order_lines = Order.query.count()
        product_count = Product.query.count()
        customer_count = Customer.query.count()
    except Exception:
        db.session.rollback()
        return jsonify({"status": "error", "database": "unavailable"}), 503
    return jsonify({
        "status": "ok",
        "database": "connected",
        "data_loaded": order_lines > 0,
        "order_lines": order_lines,
        "products": product_count,
        "customers": customer_count,
        "google_auth_configured": bool(_google_setting("GOOGLE_CLIENT_ID") and _google_setting("GOOGLE_ALLOWED_EMAILS")),
        "rag_configured": all((os.getenv(k) or "").strip() for k in ("GEMINI_API_KEY", "QDRANT_URL", "QDRANT_API_KEY")),
    })

@bp.get("/api/diagnostics/data")
def data_diagnostics():
    # Counts only; never expose file paths, customer keys, or personal data.
    return jsonify({
        "order_lines": Order.query.count(),
        "distinct_orders": db.session.query(func.count(func.distinct(Order.dataset_order_id))).scalar() or 0,
        "historical_products": Product.query.filter(Product.dataset_product_id.isnot(None)).count(),
        "all_products": Product.query.count(),
        "pseudonymous_customers": Customer.query.count(),
        "demo_inventory_products": Product.query.filter_by(is_demo=True).count(),
        "demo_suppliers": Supplier.query.filter_by(is_demo=True).count(),
    })
