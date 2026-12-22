import csv
import io
from flask import Blueprint, request, Response
from .common import Product, Order, Supplier, error, _date_arg, _product_json

bp = Blueprint("reports", __name__)

@bp.get("/api/reports/<kind>.csv")
def report(kind):
    output=io.StringIO(); writer=csv.writer(output)
    try: start=_date_arg("start"); end=_date_arg("end")
    except ValueError as e: return error(str(e),400)
    category=request.args.get("category")
    if kind=="products":
        writer.writerow(["Product","Category","Unit Price","Stock Quantity","Stock Status"])
        q=Product.query
        if category: q=q.filter_by(category=category)
        for p in q.order_by(Product.name).all(): writer.writerow([p.name,p.category,p.unit_price,p.stock_quantity,_product_json(p)["stock_status"]])
    elif kind in ("orders","sales","delivery","shipments"):
        writer.writerow(["Order ID","Product","Category","Quantity","Sales","Shipping Mode","Order Date","Delivery Status","Late Risk"])
        q=Order.query
        if start: q=q.filter(Order.order_date>=start)
        if end: q=q.filter(Order.order_date<end)
        if category: q=q.filter_by(category=category)
        for o in q.order_by(Order.order_date.desc()).limit(100000).all():
            writer.writerow([o.dataset_order_id,o.product_name,o.category,o.quantity,o.sales,o.shipping_mode,o.order_date,o.delivery_status,o.late_delivery_risk])
    elif kind=="suppliers":
        writer.writerow(["Supplier ID","Supplier Name","Category","Location","Status","Demo","Demo Performance Score"])
        for s in Supplier.query.order_by(Supplier.name).all(): writer.writerow([s.supplier_code,s.name,s.category,s.location,s.status,s.is_demo,s.performance_score])
    else: return error("Unknown report type",404)
    return Response(output.getvalue(),mimetype="text/csv",headers={"Content-Disposition":f"attachment; filename=logfob-{kind}.csv"})
