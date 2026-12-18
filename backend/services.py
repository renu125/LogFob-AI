import os, zipfile, hashlib
from datetime import datetime
import pandas as pd
from sqlalchemy import func, extract
if __package__:
    from .models import db, Product, Order, Customer, Supplier, StockMovement, PurchaseOrder
else:  # Vercel imports the entrypoint as top-level `app`, so there is no parent package.
    from models import db, Product, Order, Customer, Supplier, StockMovement, PurchaseOrder

def _clean(value, default="Unknown"):
    if pd.isna(value): return default
    return str(value).strip() or default

def import_dataco(source_path):
    """Import a DataCo CSV or ZIP archive into the active application database.

    Re-importing replaces historical order/customer aggregates while preserving
    manually maintained stock balances, demo inventory, and supplier records.
    The transaction is committed once so a failed import does not leave a partial
    historical dataset.
    """
    if not os.path.exists(source_path):
        raise FileNotFoundError(f"DataCo file not found: {source_path}")

    if zipfile.is_zipfile(source_path):
        with zipfile.ZipFile(source_path) as archive:
            member = next((n for n in archive.namelist()
                           if n.lower().endswith("datacosupplychaindataset.csv")), None)
            if not member:
                raise ValueError("DataCoSupplyChainDataset.csv was not found inside the ZIP archive.")
            with archive.open(member) as raw:
                df = pd.read_csv(raw, encoding="latin1", low_memory=False)
    elif str(source_path).lower().endswith(".csv"):
        df = pd.read_csv(source_path, encoding="latin1", low_memory=False)
    else:
        raise ValueError("Provide a ZIP archive containing DataCoSupplyChainDataset.csv or the CSV file itself.")

    keep = [
        "Order Id", "Order Item Id", "Customer Id", "Customer Segment",
        "Product Card Id", "Product Name", "Category Name", "Product Price",
        "Order Item Quantity", "Sales", "order date (DateOrders)",
        "Days for shipment (scheduled)", "Shipping Mode", "Delivery Status",
        "Order Status", "Order Country", "Order Region", "Late_delivery_risk",
        "Market", "Department Name",
    ]
    missing = [column for column in keep if column not in df.columns]
    if missing:
        raise ValueError("DataCo file is missing required columns: " + ", ".join(missing))

    df = df[keep].copy()
    df = df.dropna(subset=["Order Id", "Product Card Id", "Product Name", "order date (DateOrders)"])
    df["order date (DateOrders)"] = pd.to_datetime(df["order date (DateOrders)"], errors="coerce")
    df = df.dropna(subset=["order date (DateOrders)"])
    df = df.drop_duplicates(subset=["Order Item Id"] if "Order Item Id" in df.columns
                            else ["Order Id", "Product Card Id", "Product Name", "order date (DateOrders)"])
    if df.empty:
        raise ValueError("The DataCo file contains no valid order-line records after cleaning.")

    try:
        products = {}
        product_rows = df[["Product Card Id", "Product Name", "Category Name", "Product Price"]].drop_duplicates("Product Card Id")
        for _, row in product_rows.iterrows():
            product_key = int(row["Product Card Id"])
            product = Product.query.filter_by(dataset_product_id=product_key).first()
            if product is None:
                product = Product(
                    dataset_product_id=product_key,
                    name=_clean(row["Product Name"]),
                    category=_clean(row["Category Name"]),
                    unit_price=float(row["Product Price"]) if pd.notna(row["Product Price"]) else 0.0,
                    stock_quantity=None,
                    reorder_level=10,
                    is_demo=False,
                )
                db.session.add(product)
            else:
                product.name = _clean(row["Product Name"])
                product.category = _clean(row["Category Name"])
                if pd.notna(row["Product Price"]):
                    product.unit_price = float(row["Product Price"])
                product.is_demo = False
            products[product_key] = product

        db.session.flush()  # Assign Product IDs before bulk order insertion.

        # Orders reference customers, so remove old order rows before replacing customers.
        Order.query.delete(synchronize_session=False)
        db.session.flush()
        Customer.query.delete(synchronize_session=False)
        db.session.flush()

        customer_df = df.dropna(subset=["Customer Id"]).copy()
        customer_df["customer_key"] = customer_df["Customer Id"].map(
            lambda value: hashlib.sha256(("logfob-dataco:" + str(int(value))).encode("utf-8")).hexdigest()
        )
        for key, group in customer_df.groupby("customer_key", sort=False):
            segments = group["Customer Segment"].dropna()
            db.session.add(Customer(
                customer_key=key,
                segment=_clean(segments.iloc[0]) if len(segments) else "Unknown",
                order_count=int(group["Order Id"].nunique()),
                total_sales=float(pd.to_numeric(group["Sales"], errors="coerce").fillna(0).sum()),
                last_order_date=group["order date (DateOrders)"].max().to_pydatetime(),
            ))

        customer_map = {
            int(value): hashlib.sha256(("logfob-dataco:" + str(int(value))).encode("utf-8")).hexdigest()
            for value in df["Customer Id"].dropna().unique()
        }
        db.session.flush()

        batch = []
        for _, row in df.iterrows():
            customer_id = int(row["Customer Id"]) if pd.notna(row["Customer Id"]) else None
            product_key = int(row["Product Card Id"])
            batch.append(Order(
                dataset_order_id=int(row["Order Id"]),
                product_id=products[product_key].id,
                product_name=_clean(row["Product Name"]),
                category=_clean(row["Category Name"]),
                quantity=int(row["Order Item Quantity"]) if pd.notna(row["Order Item Quantity"]) else 0,
                sales=float(row["Sales"]) if pd.notna(row["Sales"]) else 0.0,
                order_date=row["order date (DateOrders)"].to_pydatetime(),
                scheduled_days=int(row["Days for shipment (scheduled)"]) if pd.notna(row["Days for shipment (scheduled)"]) else None,
                shipping_mode=_clean(row["Shipping Mode"]),
                delivery_status=_clean(row["Delivery Status"]),
                order_status=_clean(row["Order Status"]),
                destination_country=_clean(row["Order Country"]),
                destination_region=_clean(row["Order Region"]),
                late_delivery_risk=int(row["Late_delivery_risk"]) if pd.notna(row["Late_delivery_risk"]) else None,
                market=_clean(row["Market"]),
                department=_clean(row["Department Name"]),
                customer_key=customer_map.get(customer_id),
            ))
            if len(batch) >= 4000:
                db.session.bulk_save_objects(batch)
                batch = []
        if batch:
            db.session.bulk_save_objects(batch)

        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return {
        "rows_imported": len(df),
        "distinct_orders": int(df["Order Id"].nunique()),
        "products": len(products),
        "pseudonymous_customers": Customer.query.count(),
        "pii_fields_excluded": True,
        "customer_identifiers_hashed": True,
    }

def dashboard_data(start_date=None,end_date=None,category=None):
    orders=Order.query
    if start_date: orders=orders.filter(Order.order_date>=start_date)
    if end_date: orders=orders.filter(Order.order_date<end_date)
    if category: orders=orders.filter(Order.category==category)
    total_lines=orders.count()
    total=orders.with_entities(func.count(func.distinct(Order.dataset_order_id))).scalar() or 0
    sales=orders.with_entities(func.coalesce(func.sum(Order.sales),0)).scalar() or 0
    risky=orders.filter_by(late_delivery_risk=1).with_entities(func.count(func.distinct(Order.dataset_order_id))).scalar() or 0
    ontime=orders.filter(Order.delivery_status=="Shipping on time").with_entities(func.count(func.distinct(Order.dataset_order_id))).scalar() or 0
    advance=orders.filter(Order.delivery_status=="Advance shipping").with_entities(func.count(func.distinct(Order.dataset_order_id))).scalar() or 0
    late=orders.filter(Order.delivery_status=="Late delivery").with_entities(func.count(func.distinct(Order.dataset_order_id))).scalar() or 0
    completed=late+ontime+advance
    rate=(ontime+advance)/completed*100 if completed else None
    monthly=orders.with_entities(extract("year",Order.order_date),extract("month",Order.order_date),
        func.sum(Order.sales),func.count(func.distinct(Order.dataset_order_id))).group_by(
        extract("year",Order.order_date),extract("month",Order.order_date)).order_by(
        extract("year",Order.order_date),extract("month",Order.order_date)).all()
    statuses=orders.with_entities(Order.order_status,func.count(func.distinct(Order.dataset_order_id))).group_by(Order.order_status).all()
    delivery_statuses=orders.with_entities(Order.delivery_status,func.count(func.distinct(Order.dataset_order_id))).group_by(Order.delivery_status).all()
    geography=orders.with_entities(Order.destination_country,func.sum(Order.sales)).group_by(Order.destination_country).order_by(func.sum(Order.sales).desc()).limit(10).all()
    shipping=orders.with_entities(Order.shipping_mode,func.count(func.distinct(Order.dataset_order_id)),func.avg(Order.late_delivery_risk)).group_by(Order.shipping_mode).all()
    categories=orders.with_entities(Order.category,func.sum(Order.quantity)).group_by(Order.category).order_by(func.sum(Order.quantity).desc()).limit(8).all()
    top_products=orders.with_entities(Order.product_name,func.sum(Order.quantity).label("qty"),func.sum(Order.sales).label("sales")).group_by(Order.product_name).order_by(func.sum(Order.sales).desc()).limit(8).all()
    customer_segments=db.session.query(Customer.segment,func.count(Customer.customer_key),func.sum(Customer.total_sales)).group_by(Customer.segment).all()
    recent=orders.order_by(Order.order_date.desc()).limit(8).all()
    low_stock=Product.query.filter(Product.stock_quantity.isnot(None),Product.stock_quantity>0,Product.stock_quantity<=Product.reorder_level).limit(20).all()
    return {"kpis":{"total_orders":total,"total_order_lines":total_lines,"total_sales":round(float(sales),2),"total_products":Product.query.count(),
        "inventory_note":"Live stock is not in DataCo; stock is unknown until entered","delivery_risk_orders":risky,
        "on_time_delivery_rate":round(rate,1) if rate is not None else None},
        "monthly_sales":[{"month":f"{int(y):04d}-{int(m):02d}","sales":round(float(v or 0),2)} for y,m,v,_ in monthly if y and m],
        "monthly_orders":[{"month":f"{int(y):04d}-{int(m):02d}","orders":int(n or 0)} for y,m,_,n in monthly if y and m],
        "order_status":[{"status":s,"count":n} for s,n in statuses],
        "delivery_status":[{"status":s,"count":n} for s,n in delivery_statuses],
        "geographic_sales":[{"country":c,"sales":round(float(v or 0),2)} for c,v in geography],
        "shipping":[{"mode":m,"orders":n,"risk_rate":round(float(r or 0)*100,1)} for m,n,r in shipping],
        "category_demand":[{"category":c,"quantity":int(q or 0)} for c,q in categories],
        "top_products":[{"product":n,"quantity":int(q or 0),"sales":round(float(s or 0),2)} for n,q,s in top_products],
        "customer_segments":[{"segment":seg,"customers":int(cnt),"sales":round(float(total or 0),2)} for seg,cnt,total in customer_segments],
        "recent_activity":[{"order_id":o.dataset_order_id,"product":o.product_name,"status":o.order_status,
            "delivery_status":o.delivery_status,"date":o.order_date.isoformat() if o.order_date else None} for o in recent],
        "alerts":[{"product":p.name,"stock_quantity":p.stock_quantity,"reorder_level":p.reorder_level} for p in low_stock]}

def import_demo_suppliers(csv_path):
    df=pd.read_csv(csv_path)
    created=0
    for _,r in df.iterrows():
        code=str(r["Supplier ID"])
        if Supplier.query.filter_by(supplier_code=code).first(): continue
        db.session.add(Supplier(supplier_code=code,name=str(r["Supplier name"]),contact_name=str(r["Contact name"]),
            email=str(r["Email"]),phone=str(r["Phone"]),category=str(r["Product category"]),location=str(r["Location"]),
            status=str(r["Supplier status"]),performance_score=float(r["Demo performance score"]),is_demo=True))
        created+=1
    db.session.commit()
    return created



def import_demo_inventory(csv_path):
    df=pd.read_csv(csv_path)
    created=0
    for _,r in df.iterrows():
        name="[DEMO] "+str(r["Product name"])
        p=Product.query.filter_by(name=name).first()
        if p: continue
        p=Product(name=name,category="DEMO / "+str(r["Category"]),unit_price=float(r["Unit cost"]),
            stock_quantity=int(r["Available quantity"]),reorder_level=int(r["Reorder level"]),is_demo=True,warehouse_id=str(r["Warehouse ID"]),
            stock_updated_at=pd.to_datetime(r["Last updated date"]).to_pydatetime())
        db.session.add(p); db.session.flush()
        db.session.add(StockMovement(product_id=p.id,movement_type="IN",quantity=int(r["Available quantity"]),
            reference="DEMO-SEED",notes="Synthetic sample inventory record; not live company stock."))
        created+=1
    db.session.commit()
    return created



def assistant_context():
    """Return bounded, privacy-safe operational records for grounded Gemini answers."""
    analytics=dashboard_data()
    inventory=[{"product":p.name,"category":p.category,"stock_quantity":p.stock_quantity,
        "reorder_level":p.reorder_level,"stock_status":"Unknown" if p.stock_quantity is None else
        ("Out of Stock" if p.stock_quantity==0 else ("Low Stock" if p.stock_quantity<=(p.reorder_level or 10) else "In Stock")),
        "warehouse_id":p.warehouse_id,"demo":bool(p.is_demo)}
        for p in Product.query.order_by(Product.stock_quantity.is_(None),Product.name).limit(40).all()]
    recent_orders=[{"order_id":o.dataset_order_id,"product":o.product_name,"quantity":o.quantity,
        "sales":round(float(o.sales or 0),2),"order_date":o.order_date.isoformat() if o.order_date else None,
        "order_status":o.order_status,"delivery_status":o.delivery_status,"shipping_mode":o.shipping_mode,
        "late_delivery_risk":bool(o.late_delivery_risk)}
        for o in Order.query.order_by(Order.order_date.desc()).limit(30).all()]
    suppliers=[{"name":x.name,"category":x.category,"location":x.location,"status":x.status,
        "demo":bool(x.is_demo),"performance_score":x.performance_score}
        for x in Supplier.query.order_by(Supplier.name).limit(30).all()]
    purchase_orders=[{"po_number":x.po_number,"supplier":x.supplier.name,"product":x.product.name if x.product else None,
        "quantity":x.quantity,"status":x.status} for x in PurchaseOrder.query.order_by(PurchaseOrder.created_at.desc()).limit(20).all()]
    customer_segments=db.session.query(Customer.segment,func.count(Customer.customer_key),func.sum(Customer.total_sales)).group_by(Customer.segment).all()
    return {"analytics":analytics,"inventory":inventory,"recent_orders":recent_orders,"suppliers":suppliers,
        "purchase_orders":purchase_orders,"customer_segments":[{"segment":x[0],"customers":x[1],"sales":round(float(x[2] or 0),2)} for x in customer_segments]}


def local_assistant_answer(question, ctx=None):
    """Rule-based answer built only from validated application aggregates.

    Used when no Gemini key is configured or the Gemini call fails, so the
    chatbot still works. Returns plain text in the same shape the UI expects.
    """
    ctx = ctx or assistant_context()
    q = (question or "").lower()
    a = ctx["analytics"]; k = a["kpis"]
    money = lambda v: f"{float(v or 0):,.2f}"
    has = lambda *w: any(x in q for x in w)

    if has("low stock", "reorder", "restock", "out of stock", "stock", "inventory"):
        rows = Product.query.filter(Product.stock_quantity.isnot(None)).order_by(Product.name).all()
        known = [{"product": p.name, "stock_quantity": p.stock_quantity, "reorder_level": p.reorder_level or 10,
                  "stock_status": "Out of Stock" if p.stock_quantity == 0 else ("Low Stock" if p.stock_quantity <= (p.reorder_level or 10) else "In Stock")}
                 for p in rows]
        low = [p for p in known if p["stock_status"] in ("Low Stock", "Out of Stock")]
        if not known:
            return "No live stock quantities have been entered yet. DataCo history does not contain stock levels, so add stock under Products & Inventory."
        lines = [f"- {p['product']}: {p['stock_quantity']} on hand (reorder at {p['reorder_level']}) - {p['stock_status']}" for p in low[:8]]
        head = f"{len(low)} of {len(known)} products with entered stock need attention:" if low else f"All {len(known)} products with entered stock are above their reorder level."
        return "\n".join([head] + lines)
    if has("late", "delay", "risk", "on-time", "on time", "delivery"):
        out = [f"On-time delivery rate: {k['on_time_delivery_rate']}%. {k['delivery_risk_orders']} of {k['total_orders']} orders are flagged late-delivery risk."]
        ship = sorted(a["shipping"], key=lambda s: -s["risk_rate"])
        out += [f"- {s['mode']}: {s['orders']} orders, {s['risk_rate']}% risk" for s in ship[:4]]
        return "\n".join(out)
    if has("shipping", "ship mode"):
        return "\n".join(["Shipping modes (historical DataCo):"] + [f"- {s['mode']}: {s['orders']} orders, {s['risk_rate']}% late risk" for s in a["shipping"]])
    if has("supplier", "vendor"):
        s = sorted(ctx["suppliers"], key=lambda x: -(x["performance_score"] or 0))
        if not s: return "No suppliers have been added yet."
        return "\n".join(["Suppliers by performance score (records marked demo are synthetic):"] + [f"- {x['name']}{' [demo]' if x['demo'] else ''}: {x['performance_score']} ({x['status']})" for x in s[:6]])
    if has("purchase order", " po "):
        po = ctx["purchase_orders"]
        if not po: return "There are no purchase orders yet."
        return "\n".join(["Recent purchase orders:"] + [f"- {x['po_number']}: {x['quantity']} x {x['product']} from {x['supplier']} ({x['status']})" for x in po[:6]])
    if has("top product", "best sell", "best-sell", "popular", "product"):
        return "\n".join(["Top products by quantity sold:"] + [f"- {p['product']}: {p['quantity']} units, {money(p['sales'])} sales" for p in a["top_products"][:5]])
    if has("categor"):
        return "\n".join(["Demand by category (units):"] + [f"- {c['category']}: {c['quantity']}" for c in a["category_demand"][:6]])
    if has("country", "region", "geograph", "market"):
        return "\n".join(["Sales by destination country:"] + [f"- {g['country']}: {money(g['sales'])}" for g in a["geographic_sales"][:6]])
    if has("customer", "segment"):
        return "\n".join(["Customer segments (pseudonymous aggregates):"] + [f"- {c['segment']}: {c['customers']} customers, {money(c['sales'])} sales" for c in ctx["customer_segments"]])
    if has("forecast", "predict", "next month", "demand"):
        import importlib
        demand_forecast = importlib.import_module(f"{__package__}.ml" if __package__ else "ml").demand_forecast
        f = demand_forecast(None, 3)
        if not f.get("forecast"): return f.get("message", "Not enough history to forecast.")
        return "\n".join([f"Demand forecast (units, {f['method']}):"] + [f"- {x['month'][:7]}: {x['predicted']}" for x in f["forecast"]] + [f.get("note", "")])
    if has("trend", "month", "sales", "revenue"):
        m = a["monthly_sales"][-6:]
        return "\n".join([f"Total sales: {money(k['total_sales'])} across {k['total_orders']} orders. Last months:"] + [f"- {x['month']}: {money(x['sales'])}" for x in m])
    return (f"Overview (historical DataCo data): {k['total_orders']} orders, {money(k['total_sales'])} in sales, "
            f"{k['total_products']} products, on-time rate "
            + (f"{k['on_time_delivery_rate']}%" if k['on_time_delivery_rate'] is not None else "not available (no order history imported yet)")
            + ". "
            "Ask me about low stock, delivery risk, top products, suppliers, purchase orders, customer segments, countries or demand forecast.")
