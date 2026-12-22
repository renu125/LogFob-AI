import uuid
from datetime import datetime
from flask import Blueprint, jsonify, request
from sqlalchemy import or_
from .common import db, Product, StockMovement, Supplier, PurchaseOrder, error, body, iso, _supplier_json

bp = Blueprint("suppliers", __name__)

@bp.get("/api/suppliers")
def suppliers():
    q=Supplier.query; search=request.args.get("search","").strip()
    if search: q=q.filter(or_(Supplier.name.ilike(f"%{search}%"),Supplier.category.ilike(f"%{search}%"),Supplier.location.ilike(f"%{search}%"),Supplier.supplier_code.ilike(f"%{search}%"),Supplier.contact_name.ilike(f"%{search}%"),Supplier.email.ilike(f"%{search}%"),Supplier.phone.ilike(f"%{search}%"),Supplier.status.ilike(f"%{search}%")))
    return jsonify([_supplier_json(s) for s in q.order_by(Supplier.name).limit(500).all()])

@bp.post("/api/suppliers")
def add_supplier():
    d=body()
    if not str(d.get("name","")).strip(): return error("Supplier name is required",400)
    code=str(d.get("supplier_code") or "MAN-"+uuid.uuid4().hex[:10].upper())
    if Supplier.query.filter_by(supplier_code=code).first(): return error("Supplier code already exists",409)
    s=Supplier(supplier_code=code,name=str(d["name"]).strip()[:180],contact_name=str(d.get("contact_name",""))[:120],
        email=str(d.get("email",""))[:180],phone=str(d.get("phone",""))[:50],category=str(d.get("category",""))[:120],
        location=str(d.get("location",""))[:180],status=str(d.get("status","Active"))[:30],is_demo=bool(d.get("is_demo",False)))
    db.session.add(s); db.session.commit(); return jsonify(_supplier_json(s)),201

@bp.put("/api/suppliers/<int:sid>")
def edit_supplier(sid):
    s=Supplier.query.get_or_404(sid); d=body()
    for k in ("name","contact_name","email","phone","category","location","status"):
        if k in d: setattr(s,k,str(d[k])[:180])
    db.session.commit(); return jsonify(_supplier_json(s))

@bp.get("/api/purchase-orders")
def purchase_orders():
    rows=PurchaseOrder.query.order_by(PurchaseOrder.created_at.desc()).limit(500).all()
    return jsonify([{"id":p.id,"po_number":p.po_number,"supplier":p.supplier.name,"product":p.product.name if p.product else None,
        "quantity":p.quantity,"unit_cost":p.unit_cost,"status":p.status,"expected_date":iso(p.expected_date)} for p in rows])

@bp.post("/api/purchase-orders")
def create_purchase_order():
    d=body()
    try:
        supplier=Supplier.query.get_or_404(int(d.get("supplier_id"))); product=Product.query.get_or_404(int(d.get("product_id")))
        qty=int(d.get("quantity")); cost=float(d.get("unit_cost",0))
        if qty<=0 or cost<0: raise ValueError()
        po=PurchaseOrder(po_number="PO-"+uuid.uuid4().hex[:10].upper(),supplier_id=supplier.id,product_id=product.id,
            quantity=qty,unit_cost=cost,status="Draft")
        db.session.add(po); db.session.commit()
        return jsonify({"id":po.id,"po_number":po.po_number,"status":po.status}),201
    except (ValueError,TypeError): db.session.rollback(); return error("Valid supplier, product, positive quantity and non-negative unit cost are required.",400)

@bp.put("/api/purchase-orders/<int:poid>")
def update_purchase_order(poid):
    po=PurchaseOrder.query.get_or_404(poid); d=body(); status=str(d.get("status",""))
    if status not in ("Draft","Approved","Received","Cancelled"): return error("Invalid purchase-order status.",400)
    if po.status=="Received" and status!="Received": return error("A received purchase order cannot be reopened or reversed.",409)
    if status=="Received" and po.status!="Received":
        if po.product.stock_quantity is None: return error("Set an opening stock balance for this product before receiving the purchase order.",409)
        po.product.stock_quantity+=po.quantity
        po.product.stock_updated_at=datetime.utcnow()
        db.session.add(StockMovement(product_id=po.product_id,movement_type="IN",quantity=po.quantity,reference=po.po_number,notes="Received purchase order"))
    po.status=status; db.session.commit(); return jsonify({"id":po.id,"status":po.status})
