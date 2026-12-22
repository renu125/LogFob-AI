from flask import Blueprint, jsonify, request
from sqlalchemy import or_, func
from .common import Order, Customer, error, iso, customer_code, order_rows, match_orders, _date_arg, _order_json

bp = Blueprint("orders", __name__)

@bp.get("/api/orders/<int:order_id>")
def order_detail(order_id):
    rows=order_rows(order_id)
    if not rows: return error("Order not found.",404)
    first=rows[0]
    return jsonify({"order_id":order_id,"order_status":first.order_status,
        "order_date":iso(first.order_date),
        "customer_id":(customer_code(first.customer_key)) if first.customer_key else None,
        "line_items":[_order_json(o) for o in rows],
        "total_quantity":sum(o.quantity for o in rows),"total_sales":round(sum(o.sales for o in rows),2),
        "shipping_mode":first.shipping_mode,"delivery_status":first.delivery_status})

@bp.get("/api/orders")
def orders():
    q=Order.query; search=request.args.get("search","").strip()
    if search:
        term=search.lstrip("#")
        q=match_orders(q,term)
    if request.args.get("status"): q=q.filter_by(delivery_status=request.args["status"])
    if request.args.get("order_status"): q=q.filter_by(order_status=request.args["order_status"])
    if request.args.get("shipping_mode"): q=q.filter_by(shipping_mode=request.args["shipping_mode"])
    try:
        start=_date_arg("start"); end=_date_arg("end")
    except ValueError as e: return error(str(e),400)
    if start: q=q.filter(Order.order_date>=start)
    if end: q=q.filter(Order.order_date<end)
    try: limit=max(1,min(int(request.args.get("limit",200)),1000))
    except (TypeError,ValueError): return error("limit must be a positive integer.",400)
    return jsonify([_order_json(o) for o in q.order_by(Order.order_date.desc()).limit(limit).all()])

@bp.get("/api/shipments")
def shipments():
    q=Order.query
    search=request.args.get("search","").strip()
    if search:
        term=search.lstrip("#")
        q=match_orders(q,term)
    if request.args.get("status"):
        q=q.filter_by(delivery_status=request.args["status"])
    try:
        limit=max(1,min(int(request.args.get("limit",500)),1000))
    except (TypeError, ValueError):
        return error("limit must be a positive integer.",400)
    grouped=(q.with_entities(Order.dataset_order_id, func.max(Order.order_date).label("latest_date"))
        .group_by(Order.dataset_order_id).order_by(func.max(Order.order_date).desc()).limit(limit).all())
    results=[]
    for order_id, _latest in grouped:
        lines=order_rows(order_id)
        if not lines:
            continue
        first=lines[0]
        products=list(dict.fromkeys(line.product_name for line in lines if line.product_name))
        results.append({
            "id": order_id,
            "product": " / ".join(products),
            "quantity": sum(line.quantity or 0 for line in lines),
            "sales": round(sum(line.sales or 0 for line in lines),2),
            "line_count": len(lines),
            "shipping_mode": first.shipping_mode,
            "order_date": iso(first.order_date),
            "scheduled_days": first.scheduled_days,
            "delivery_status": first.delivery_status,
            "order_status": first.order_status,
            "destination_country": first.destination_country,
            "destination_region": first.destination_region,
            "late_delivery_risk": first.late_delivery_risk,
        })
    return jsonify(results)

@bp.get("/api/shipments/<int:order_id>")
def shipment_detail(order_id):
    rows=order_rows(order_id)
    if not rows:
        return error("Shipment record not found.",404)
    first=rows[0]
    return jsonify({
        "order_id": order_id,
        "order_date": iso(first.order_date),
        "shipping_mode": first.shipping_mode,
        "scheduled_days": first.scheduled_days,
        "delivery_status": first.delivery_status,
        "order_status": first.order_status,
        "late_delivery_risk": bool(first.late_delivery_risk),
        "destination_country": first.destination_country,
        "destination_region": first.destination_region,
        "line_count": len(rows),
        "quantity": sum(row.quantity or 0 for row in rows),
        "sales": round(sum(row.sales or 0 for row in rows), 2),
        "note": "Historical DataCo delivery outcome; no live GPS or current ETA is available."
    })

@bp.get("/api/customers")
def customers():
    search=request.args.get("search","").strip()
    q=Customer.query
    if search:
        normalized=(search[2:] if search.upper().startswith("C-") else search).strip().lower()
        q=q.filter(or_(Customer.customer_key.ilike(f"%{normalized}%"),Customer.customer_key.ilike(f"{normalized}%"),Customer.segment.ilike(f"%{search}%")))
    rows=q.order_by(Customer.total_sales.desc()).limit(500).all()
    return jsonify([{"customer_id":customer_code(c.customer_key),"customer_key":c.customer_key[:16],
        "segment":c.segment,"order_count":c.order_count,"total_sales":round(c.total_sales,2),
        "last_order_date":iso(c.last_order_date)} for c in rows])

@bp.get("/api/customers/<key>")
def customer_detail(key):
    c=Customer.query.filter(Customer.customer_key.startswith(key)).first_or_404()
    rows=Order.query.filter_by(customer_key=c.customer_key).order_by(Order.order_date.desc()).limit(100).all()
    return jsonify({"customer_id":customer_code(c.customer_key),"segment":c.segment,
        "order_count":c.order_count,"total_sales":round(c.total_sales,2),
        "last_order_date":iso(c.last_order_date),
        "orders":[_order_json(o) for o in rows]})
