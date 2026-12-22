from datetime import datetime
from flask import Blueprint, jsonify, request
from sqlalchemy import or_
from .common import db, Product, StockMovement, PurchaseOrder, error, body, _product_json

bp = Blueprint("products", __name__)

@bp.get("/api/products")
def products():
    q=Product.query; search=request.args.get("search","").strip()
    if search: q=q.filter(or_(Product.name.ilike(f"%{search}%"),Product.category.ilike(f"%{search}%"),Product.dataset_product_id.cast(db.String).ilike(f"%{search.lstrip(chr(35))}%")))
    category=request.args.get("category")
    if category: q=q.filter_by(category=category)
    sort=request.args.get("sort","name")
    q=q.order_by(Product.unit_price.desc() if sort=="price" else Product.name.asc())
    return jsonify([_product_json(p) for p in q.limit(1000).all()])

@bp.post("/api/products")
def add_product():
    d=body()
    if not str(d.get("name","")).strip(): return error("Product name is required",400)
    try:
        price=float(d.get("unit_price",0)); stock=d.get("stock_quantity"); reorder=int(d.get("reorder_level",10))
        if price<0 or reorder<0 or (stock is not None and int(stock)<0): raise ValueError()
        p=Product(name=str(d["name"]).strip()[:220],category=str(d.get("category","Uncategorized"))[:120],
            unit_price=price,stock_quantity=None if stock is None else int(stock),reorder_level=reorder,warehouse_id=str(d.get("warehouse_id",""))[:60] or None,stock_updated_at=datetime.utcnow() if stock is not None else None)
        db.session.add(p); db.session.commit(); return jsonify(_product_json(p)),201
    except (ValueError,TypeError): db.session.rollback(); return error("Price, stock and reorder level must be valid non-negative numbers",400)

@bp.put("/api/products/<int:pid>")
def edit_product(pid):
    p=Product.query.get_or_404(pid); d=body()
    try:
        if "name" in d:
            if not str(d["name"]).strip(): return error("Product name cannot be empty",400)
            p.name=str(d["name"]).strip()[:220]
        if "category" in d: p.category=str(d["category"]).strip()[:120]
        if "unit_price" in d:
            p.unit_price=float(d["unit_price"])
            if p.unit_price<0: raise ValueError()
        if "stock_quantity" in d:
            p.stock_quantity=None if d["stock_quantity"] is None else int(d["stock_quantity"])
            if p.stock_quantity is not None and p.stock_quantity<0: raise ValueError()
            p.stock_updated_at=datetime.utcnow() if p.stock_quantity is not None else None
        if "warehouse_id" in d: p.warehouse_id=str(d["warehouse_id"]).strip()[:60] or None
        if "reorder_level" in d:
            p.reorder_level=int(d["reorder_level"])
            if p.reorder_level<0: raise ValueError()
        db.session.commit(); return jsonify(_product_json(p))
    except (ValueError,TypeError): db.session.rollback(); return error("Invalid product fields",400)

@bp.delete("/api/products/<int:pid>")
def delete_product(pid):
    p=Product.query.get_or_404(pid)
    if p.dataset_product_id is not None: return error("Historical benchmark products are protected; edit stock fields instead.",409)
    if StockMovement.query.filter_by(product_id=pid).first() or PurchaseOrder.query.filter_by(product_id=pid).first():
        return error("This product has inventory or purchase-order history and cannot be deleted.",409)
    db.session.delete(p); db.session.commit(); return jsonify({"deleted":True})

@bp.get("/api/inventory/summary")
def inventory_summary():
    products=Product.query.all()
    known=[p for p in products if p.stock_quantity is not None]
    return jsonify({"products":len(products),"known_stock_products":len(known),
        "unknown_stock_products":len(products)-len(known),
        "low_stock":sum(1 for p in known if 0<p.stock_quantity<=(p.reorder_level or 10)),
        "out_of_stock":sum(1 for p in known if p.stock_quantity==0),
        "inventory_value":round(sum(p.stock_quantity*p.unit_price for p in known),2)})

@bp.get("/api/inventory/movements")
def inventory_movements():
    rows=StockMovement.query.order_by(StockMovement.created_at.desc()).limit(500).all()
    return jsonify([{"id":m.id,"product_id":m.product_id,"product":m.product.name,"type":m.movement_type,
        "quantity":m.quantity,"reference":m.reference,"notes":m.notes,"created_at":m.created_at.isoformat()} for m in rows])

@bp.post("/api/inventory/movements")
def add_inventory_movement():
    d=body(); p=Product.query.get_or_404(d.get("product_id"))
    try:
        qty=int(d.get("quantity",0)); kind=str(d.get("type","")).upper()
        if qty<=0 or kind not in ("IN","OUT"): raise ValueError()
        if p.stock_quantity is None: return error("Stock balance is unknown. Set an opening stock quantity before recording movements.",409)
        current=p.stock_quantity
        if kind=="OUT" and current<qty: return error("Insufficient stock for this movement.",409)
        p.stock_quantity=current+qty if kind=="IN" else current-qty
        p.stock_updated_at=datetime.utcnow()
        m=StockMovement(product_id=p.id,movement_type=kind,quantity=qty,reference=str(d.get("reference",""))[:120],notes=str(d.get("notes",""))[:500])
        db.session.add(m); db.session.commit()
        return jsonify({"movement_id":m.id,"product":_product_json(p)}),201
    except (ValueError,TypeError): db.session.rollback(); return error("Movement type must be IN or OUT and quantity must be a positive integer.",400)
