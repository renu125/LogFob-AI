import os, sys, csv, io, uuid, hashlib, re, importlib, tempfile
from sqlalchemy import inspect, text
from pathlib import Path
from datetime import datetime, date, timedelta
from flask import Flask, jsonify, request, Response, session, send_from_directory
from flask_cors import CORS
from sqlalchemy import or_, func
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

# Dual-mode imports.
#  * Package mode  - `gunicorn backend.app:app`, `from backend.app import app`, pytest, scripts/*.py
#                    (__package__ == "backend"): sibling modules are imported relatively.
#  * Top-level mode - Vercel service with root "backend" and entrypoint "app:app" imports this file
#                    as the top-level module `app` (__package__ is empty), so relative imports
#                    would raise "attempted relative import with no known parent package".
if __package__:
    from .config import Config
    from .models import db, Product, Order, StockMovement, Supplier, PurchaseOrder, Customer, Document, User
    from .services import dashboard_data, assistant_context
    from .ml import train_delivery_models, demand_forecast
else:
    _BACKEND_DIR = str(Path(__file__).resolve().parent)
    if _BACKEND_DIR not in sys.path:
        sys.path.insert(0, _BACKEND_DIR)
    from config import Config
    from models import db, Product, Order, StockMovement, Supplier, PurchaseOrder, Customer, Document, User
    from services import dashboard_data, assistant_context
    from ml import train_delivery_models, demand_forecast


def _sibling(name):
    """Import a sibling module lazily in either package or top-level mode."""
    return importlib.import_module(f"{__package__}.{name}" if __package__ else name)


def _upload_folder(app):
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
            "reorder_level":p.reorder_level,"stock_status":status,"historical_dataset":p.dataset_product_id is not None,"is_demo":bool(p.is_demo),"warehouse_id":p.warehouse_id,"stock_updated_at":p.stock_updated_at.isoformat() if p.stock_updated_at else None}

def _supplier_json(s):
    return {"id":s.id,"supplier_code":s.supplier_code,"name":s.name,"contact_name":s.contact_name,"email":s.email,
            "phone":s.phone,"category":s.category,"location":s.location,"status":s.status,
            "performance_score":s.performance_score,"is_demo":s.is_demo}

def _order_json(o):
    return {"id":o.dataset_order_id,"product":o.product_name,"category":o.category,"quantity":o.quantity,"sales":o.sales,
            "shipping_mode":o.shipping_mode,"order_date":o.order_date.isoformat() if o.order_date else None,
            "scheduled_days":o.scheduled_days,"delivery_status":o.delivery_status,"order_status":o.order_status,"destination_country":o.destination_country,"destination_region":o.destination_region,"customer_id":("C-"+o.customer_key[:10].upper()) if o.customer_key else None,"late_delivery_risk":o.late_delivery_risk}

def create_app(test_config=None):
    frontend_dist = (Path(__file__).resolve().parent.parent / "frontend" / "dist").resolve()
    app = Flask(__name__, static_folder=str(frontend_dist), static_url_path="")
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    CORS(app, origins=app.config["CORS_ORIGINS"], supports_credentials=True)

    # Serve the built React application from Flask so the whole product uses
    # one origin and one Render Web Service. API routes remain under /api/.
    @app.get("/")
    def frontend_index():
        return send_from_directory(app.static_folder, "index.html")

    @app.get("/<path:frontend_path>")
    def frontend_files(frontend_path):
        if frontend_path.startswith("api/"):
            return jsonify({"error": "API endpoint not found."}), 404
        candidate = (Path(app.static_folder) / frontend_path).resolve()
        if candidate.is_file() and Path(app.static_folder) in candidate.parents:
            return send_from_directory(app.static_folder, frontend_path)
        return send_from_directory(app.static_folder, "index.html")
    app.config.setdefault("SESSION_COOKIE_HTTPONLY", True)
    app.config.setdefault("SESSION_COOKIE_SAMESITE", "Lax")
    app.config.setdefault("SESSION_COOKIE_SECURE", False)
    app.config.setdefault("PERMANENT_SESSION_LIFETIME", timedelta(hours=12))
    db.init_app(app)

    @app.before_request
    def require_login_for_api():
        if not request.path.startswith("/api/") or request.method == "OPTIONS":
            return None
        public_endpoints = {
            "/api/health", "/api/auth/status", "/api/auth/setup",
            "/api/auth/login", "/api/auth/google", "/api/auth/logout",
        }
        if request.path in public_endpoints:
            return None
        user_id = session.get("user_id")
        if not user_id:
            return jsonify({"error": "Authentication required. Please sign in."}), 401
        user = db.session.get(User, user_id)
        if not user or not user.is_active:
            session.clear()
            return jsonify({"error": "Your session is no longer valid. Please sign in again."}), 401
        return None
    with app.app_context():
        db.create_all()
        # Safe additive migrations for databases created by earlier LogFob AI builds.
        user_columns={c["name"] for c in inspect(db.engine).get_columns("user")}
        if "email" not in user_columns:
            with db.engine.begin() as conn:
                conn.execute(text('ALTER TABLE "user" ADD COLUMN email VARCHAR(255)'))
        if "google_sub" not in user_columns:
            with db.engine.begin() as conn:
                conn.execute(text('ALTER TABLE "user" ADD COLUMN google_sub VARCHAR(255)'))
        with db.engine.begin() as conn:
            conn.execute(text('CREATE UNIQUE INDEX IF NOT EXISTS ux_user_email ON "user" (email)'))
            conn.execute(text('CREATE UNIQUE INDEX IF NOT EXISTS ux_user_google_sub ON "user" (google_sub)'))
        product_columns={c["name"] for c in inspect(db.engine).get_columns("product")}
        product_migrations={
            "is_demo":"BOOLEAN NOT NULL DEFAULT FALSE",
            "warehouse_id":"VARCHAR(60)",
            "stock_updated_at":"TIMESTAMP"
        }
        for column,definition in product_migrations.items():
            if column not in product_columns:
                with db.engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE product ADD COLUMN {column} {definition}"))
        order_columns={c["name"] for c in inspect(db.engine).get_columns("order")}
        order_migrations={
            "customer_key":"VARCHAR(64)",
            "order_status":"VARCHAR(80)",
            "destination_country":"VARCHAR(120)",
            "destination_region":"VARCHAR(120)"
        }
        for column,definition in order_migrations.items():
            if column not in order_columns:
                with db.engine.begin() as conn:
                    conn.execute(text(f'ALTER TABLE "order" ADD COLUMN {column} {definition}'))


    @app.get("/api/auth/status")
    def auth_status():
        user_count = User.query.count()
        user = db.session.get(User, session.get("user_id")) if session.get("user_id") else None
        return jsonify({
            "setup_required": user_count == 0,
            "authenticated": bool(user and user.is_active),
            "user": ({"id": user.id, "username": user.username, "role": user.role} if user and user.is_active else None),
        })

    @app.post("/api/auth/setup")
    def auth_setup():
        if User.query.count() > 0:
            return jsonify({"error": "Initial setup is already complete. Please sign in."}), 409
        data = request.get_json(silent=True) or {}
        username = str(data.get("username", "")).strip().lower()
        password = str(data.get("password", ""))
        if not re.fullmatch(r"[a-z0-9_.-]{3,40}", username):
            return jsonify({"error": "Username must be 3–40 characters and use letters, numbers, dot, underscore or hyphen."}), 400
        if len(password) < 12:
            return jsonify({"error": "Use a password with at least 12 characters."}), 400
        user = User(username=username, password_hash=generate_password_hash(password), role="admin")
        db.session.add(user)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            return jsonify({"error": "The first account could not be created. Please retry."}), 409
        session.clear()
        session.permanent = True
        session["user_id"] = user.id
        return jsonify({"authenticated": True, "user": {"id": user.id, "username": user.username, "role": user.role}}), 201

    @app.post("/api/auth/login")
    def auth_login():
        data = request.get_json(silent=True) or {}
        username = str(data.get("username", "")).strip().lower()
        password = str(data.get("password", ""))
        user = User.query.filter_by(username=username).first()
        if not user or not user.is_active or not check_password_hash(user.password_hash, password):
            return jsonify({"error": "Incorrect username or password."}), 401
        session.clear()
        session.permanent = True
        session["user_id"] = user.id
        user.last_login_at = datetime.utcnow()
        db.session.commit()
        return jsonify({"authenticated": True, "user": {"id": user.id, "username": user.username, "role": user.role}})

    def _google_setting(name):
        """Read a Google setting; treat .env.example placeholders as 'not set'."""
        value = (os.getenv(name) or "").strip().strip("\"'")
        return "" if value.lower().startswith("your-") else value

    @app.post("/api/auth/google")
    def auth_google():
        client_id = _google_setting("GOOGLE_CLIENT_ID")
        allowed_emails = {
            item.strip().strip("\"'").lower()
            for item in (os.getenv("GOOGLE_ALLOWED_EMAILS") or "").split(",")
            if item.strip() and not item.strip().lower().startswith("your-")
        }
        if not client_id:
            return jsonify({"error": "Google sign-in is not configured. Set GOOGLE_CLIENT_ID in the backend environment (.env locally, Render Environment in production)."}), 503
        if not allowed_emails:
            return jsonify({"error": "Google sign-in is restricted. Set GOOGLE_ALLOWED_EMAILS (comma-separated) in the backend environment."}), 503

        data = request.get_json(silent=True) or {}
        credential = str(data.get("credential", "")).strip()
        if not credential:
            return jsonify({"error": "Google credential is missing."}), 400

        try:
            from google.oauth2 import id_token
            from google.auth.transport import requests as google_requests
            from google.auth.exceptions import GoogleAuthError, TransportError

            class _TimeoutRequest(google_requests.Request):
                # Google's default is 120 s, longer than gunicorn's 30 s worker timeout.
                def __call__(self, url, method="GET", body=None, headers=None, timeout=8, **kwargs):
                    return super().__call__(url, method=method, body=body, headers=headers, timeout=timeout, **kwargs)

            claims = id_token.verify_oauth2_token(
                credential, _TimeoutRequest(), audience=client_id, clock_skew_in_seconds=10
            )
        except TransportError as exc:
            app.logger.exception("Google sign-in: could not reach Google to verify the token: %s", exc)
            return jsonify({"error": "Could not reach Google to verify the sign-in. Please try again in a moment."}), 503
        except (ValueError, GoogleAuthError) as exc:
            reason = str(exc).lower()
            app.logger.warning("Google sign-in rejected: %s", exc)
            if "audience" in reason or "recipient" in reason:
                message = ("Google sign-in rejected: the Client ID does not match. GOOGLE_CLIENT_ID (backend) must be "
                           "exactly the same as VITE_GOOGLE_CLIENT_ID used when the frontend was built.")
            elif "expired" in reason:
                message = "The Google sign-in expired. Please click the Google button again."
            elif "too early" in reason or "too late" in reason or "clock" in reason:
                message = "Google sign-in failed because the server clock is out of sync. Please try again shortly."
            else:
                message = "Google identity could not be verified. Please try signing in again."
            return jsonify({"error": message}), 401
        except Exception as exc:
            app.logger.exception("Google sign-in failed unexpectedly: %s", exc)
            return jsonify({"error": f"Google sign-in failed on the server ({type(exc).__name__}). Check the server logs."}), 500

        email = str(claims.get("email", "")).strip().lower()
        google_sub = str(claims.get("sub", "")).strip()
        if not email or not google_sub or claims.get("email_verified") is not True:
            return jsonify({"error": "Use a Google account with a verified email address."}), 403
        if email not in allowed_emails:
            return jsonify({"error": "This Google account is not authorized for this LogFob workspace."}), 403

        user = User.query.filter(
            (User.google_sub == google_sub) | (User.email == email)
        ).first()
        if user:
            if user.google_sub and user.google_sub != google_sub:
                return jsonify({"error": "This email is already linked to a different Google identity."}), 409
            user.email = email
            user.google_sub = google_sub
        else:
            base = re.sub(r"[^a-z0-9_.-]", "-", email.split("@", 1)[0].lower()).strip(".-_")[:32] or "google-user"
            username = base
            suffix = 1
            while User.query.filter_by(username=username).first():
                suffix += 1
                username = f"{base[:35]}-{suffix}"
            user = User(
                username=username,
                password_hash=generate_password_hash(uuid.uuid4().hex),
                email=email,
                google_sub=google_sub,
                role="admin",
            )
            db.session.add(user)

        user.last_login_at = datetime.utcnow()
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            return jsonify({"error": "Google account could not be linked. Please contact the workspace administrator."}), 409

        session.clear()
        session.permanent = True
        session["user_id"] = user.id
        return jsonify({
            "authenticated": True,
            "user": {"id": user.id, "username": user.username, "role": user.role},
        })

    @app.get("/api/auth/me")
    def auth_me():
        user = db.session.get(User, session.get("user_id")) if session.get("user_id") else None
        if not user or not user.is_active:
            return jsonify({"error": "Authentication required."}), 401
        return jsonify({"id": user.id, "username": user.username, "role": user.role})

    @app.post("/api/auth/logout")
    def auth_logout():
        session.clear()
        return jsonify({"logged_out": True})

    @app.get("/api/health")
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

    @app.get("/api/diagnostics/data")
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

    @app.get("/api/dashboard")
    def dashboard():
        try: return jsonify(dashboard_data(_date_arg("start"),_date_arg("end"),request.args.get("category") or None))
        except ValueError as e: return jsonify({"error":str(e)}),400

    @app.get("/api/analytics")
    def analytics():
        try: data=dashboard_data(_date_arg("start"),_date_arg("end"),request.args.get("category") or None)
        except ValueError as e: return jsonify({"error":str(e)}),400
        return jsonify(data)

    @app.get("/api/products")
    def products():
        q=Product.query; search=request.args.get("search","").strip()
        if search: q=q.filter(or_(Product.name.ilike(f"%{search}%"),Product.category.ilike(f"%{search}%"),Product.dataset_product_id.cast(db.String).ilike(f"%{search.lstrip(chr(35))}%")))
        category=request.args.get("category")
        if category: q=q.filter_by(category=category)
        sort=request.args.get("sort","name")
        q=q.order_by(Product.unit_price.desc() if sort=="price" else Product.name.asc())
        return jsonify([_product_json(p) for p in q.limit(1000).all()])

    @app.post("/api/products")
    def add_product():
        d=request.get_json(silent=True) or {}
        if not str(d.get("name","")).strip(): return jsonify({"error":"Product name is required"}),400
        try:
            price=float(d.get("unit_price",0)); stock=d.get("stock_quantity"); reorder=int(d.get("reorder_level",10))
            if price<0 or reorder<0 or (stock is not None and int(stock)<0): raise ValueError()
            p=Product(name=str(d["name"]).strip()[:220],category=str(d.get("category","Uncategorized"))[:120],
                unit_price=price,stock_quantity=None if stock is None else int(stock),reorder_level=reorder,warehouse_id=str(d.get("warehouse_id",""))[:60] or None,stock_updated_at=datetime.utcnow() if stock is not None else None)
            db.session.add(p); db.session.commit(); return jsonify(_product_json(p)),201
        except (ValueError,TypeError): db.session.rollback(); return jsonify({"error":"Price, stock and reorder level must be valid non-negative numbers"}),400

    @app.put("/api/products/<int:pid>")
    def edit_product(pid):
        p=Product.query.get_or_404(pid); d=request.get_json(silent=True) or {}
        try:
            if "name" in d:
                if not str(d["name"]).strip(): return jsonify({"error":"Product name cannot be empty"}),400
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
        except (ValueError,TypeError): db.session.rollback(); return jsonify({"error":"Invalid product fields"}),400

    @app.delete("/api/products/<int:pid>")
    def delete_product(pid):
        p=Product.query.get_or_404(pid)
        if p.dataset_product_id is not None: return jsonify({"error":"Historical benchmark products are protected; edit stock fields instead."}),409
        if StockMovement.query.filter_by(product_id=pid).first() or PurchaseOrder.query.filter_by(product_id=pid).first():
            return jsonify({"error":"This product has inventory or purchase-order history and cannot be deleted."}),409
        db.session.delete(p); db.session.commit(); return jsonify({"deleted":True})

    @app.get("/api/inventory/summary")
    def inventory_summary():
        products=Product.query.all()
        known=[p for p in products if p.stock_quantity is not None]
        return jsonify({"products":len(products),"known_stock_products":len(known),
            "unknown_stock_products":len(products)-len(known),
            "low_stock":sum(1 for p in known if 0<p.stock_quantity<=(p.reorder_level or 10)),
            "out_of_stock":sum(1 for p in known if p.stock_quantity==0),
            "inventory_value":round(sum(p.stock_quantity*p.unit_price for p in known),2)})

    @app.get("/api/inventory/movements")
    def inventory_movements():
        rows=StockMovement.query.order_by(StockMovement.created_at.desc()).limit(500).all()
        return jsonify([{"id":m.id,"product_id":m.product_id,"product":m.product.name,"type":m.movement_type,
            "quantity":m.quantity,"reference":m.reference,"notes":m.notes,"created_at":m.created_at.isoformat()} for m in rows])

    @app.post("/api/inventory/movements")
    def add_inventory_movement():
        d=request.get_json(silent=True) or {}; p=Product.query.get_or_404(d.get("product_id"))
        try:
            qty=int(d.get("quantity",0)); kind=str(d.get("type","")).upper()
            if qty<=0 or kind not in ("IN","OUT"): raise ValueError()
            if p.stock_quantity is None: return jsonify({"error":"Stock balance is unknown. Set an opening stock quantity before recording movements."}),409
            current=p.stock_quantity
            if kind=="OUT" and current<qty: return jsonify({"error":"Insufficient stock for this movement."}),409
            p.stock_quantity=current+qty if kind=="IN" else current-qty
            p.stock_updated_at=datetime.utcnow()
            m=StockMovement(product_id=p.id,movement_type=kind,quantity=qty,reference=str(d.get("reference",""))[:120],notes=str(d.get("notes",""))[:500])
            db.session.add(m); db.session.commit()
            return jsonify({"movement_id":m.id,"product":_product_json(p)}),201
        except (ValueError,TypeError): db.session.rollback(); return jsonify({"error":"Movement type must be IN or OUT and quantity must be a positive integer."}),400

    @app.get("/api/orders/<int:order_id>")
    def order_detail(order_id):
        rows=Order.query.filter_by(dataset_order_id=order_id).order_by(Order.id).all()
        if not rows: return jsonify({"error":"Order not found."}),404
        first=rows[0]
        return jsonify({"order_id":order_id,"order_status":first.order_status,
            "order_date":first.order_date.isoformat() if first.order_date else None,
            "customer_id":("C-"+first.customer_key[:10].upper()) if first.customer_key else None,
            "line_items":[_order_json(o) for o in rows],
            "total_quantity":sum(o.quantity for o in rows),"total_sales":round(sum(o.sales for o in rows),2),
            "shipping_mode":first.shipping_mode,"delivery_status":first.delivery_status})

    @app.get("/api/orders")
    def orders():
        q=Order.query; search=request.args.get("search","").strip()
        if search:
            term=search.lstrip("#")
            q=q.filter(or_(Order.product_name.ilike(f"%{term}%"),Order.dataset_order_id.cast(db.String).ilike(f"%{term}%"),Order.order_status.ilike(f"%{term}%"),Order.delivery_status.ilike(f"%{term}%"),Order.shipping_mode.ilike(f"%{term}%"),Order.destination_country.ilike(f"%{term}%"),Order.destination_region.ilike(f"%{term}%")))
        if request.args.get("status"): q=q.filter_by(delivery_status=request.args["status"])
        if request.args.get("order_status"): q=q.filter_by(order_status=request.args["order_status"])
        if request.args.get("shipping_mode"): q=q.filter_by(shipping_mode=request.args["shipping_mode"])
        try:
            start=_date_arg("start"); end=_date_arg("end")
        except ValueError as e: return jsonify({"error":str(e)}),400
        if start: q=q.filter(Order.order_date>=start)
        if end: q=q.filter(Order.order_date<end)
        try: limit=max(1,min(int(request.args.get("limit",200)),1000))
        except (TypeError,ValueError): return jsonify({"error":"limit must be a positive integer."}),400
        return jsonify([_order_json(o) for o in q.order_by(Order.order_date.desc()).limit(limit).all()])

    @app.get("/api/shipments")
    def shipments():
        q=Order.query
        search=request.args.get("search","").strip()
        if search:
            term=search.lstrip("#")
            q=q.filter(or_(
                Order.product_name.ilike(f"%{term}%"),
                Order.dataset_order_id.cast(db.String).ilike(f"%{term}%"),
                Order.shipping_mode.ilike(f"%{term}%"),
                Order.delivery_status.ilike(f"%{term}%"),
                Order.order_status.ilike(f"%{term}%"),
                Order.destination_country.ilike(f"%{term}%"),
                Order.destination_region.ilike(f"%{term}%"),
            ))
        if request.args.get("status"):
            q=q.filter_by(delivery_status=request.args["status"])
        try:
            limit=max(1,min(int(request.args.get("limit",500)),1000))
        except (TypeError, ValueError):
            return jsonify({"error":"limit must be a positive integer."}),400
        grouped=(q.with_entities(Order.dataset_order_id, func.max(Order.order_date).label("latest_date"))
            .group_by(Order.dataset_order_id).order_by(func.max(Order.order_date).desc()).limit(limit).all())
        results=[]
        for order_id, _latest in grouped:
            lines=Order.query.filter_by(dataset_order_id=order_id).order_by(Order.id).all()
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
                "order_date": first.order_date.isoformat() if first.order_date else None,
                "scheduled_days": first.scheduled_days,
                "delivery_status": first.delivery_status,
                "order_status": first.order_status,
                "destination_country": first.destination_country,
                "destination_region": first.destination_region,
                "late_delivery_risk": first.late_delivery_risk,
            })
        return jsonify(results)

    @app.get("/api/shipments/<int:order_id>")
    def shipment_detail(order_id):
        rows=Order.query.filter_by(dataset_order_id=order_id).order_by(Order.id).all()
        if not rows:
            return jsonify({"error":"Shipment record not found."}),404
        first=rows[0]
        return jsonify({
            "order_id": order_id,
            "order_date": first.order_date.isoformat() if first.order_date else None,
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

    @app.get("/api/customers")
    def customers():
        search=request.args.get("search","").strip()
        q=Customer.query
        if search:
            normalized=(search[2:] if search.upper().startswith("C-") else search).strip().lower()
            q=q.filter(or_(Customer.customer_key.ilike(f"%{normalized}%"),Customer.customer_key.ilike(f"{normalized}%"),Customer.segment.ilike(f"%{search}%")))
        rows=q.order_by(Customer.total_sales.desc()).limit(500).all()
        return jsonify([{"customer_id":"C-"+c.customer_key[:10].upper(),"customer_key":c.customer_key[:16],
            "segment":c.segment,"order_count":c.order_count,"total_sales":round(c.total_sales,2),
            "last_order_date":c.last_order_date.isoformat() if c.last_order_date else None} for c in rows])

    @app.get("/api/customers/<key>")
    def customer_detail(key):
        c=Customer.query.filter(Customer.customer_key.startswith(key)).first_or_404()
        rows=Order.query.filter_by(customer_key=c.customer_key).order_by(Order.order_date.desc()).limit(100).all()
        return jsonify({"customer_id":"C-"+c.customer_key[:10].upper(),"segment":c.segment,
            "order_count":c.order_count,"total_sales":round(c.total_sales,2),
            "last_order_date":c.last_order_date.isoformat() if c.last_order_date else None,
            "orders":[_order_json(o) for o in rows]})

    @app.get("/api/suppliers")
    def suppliers():
        q=Supplier.query; search=request.args.get("search","").strip()
        if search: q=q.filter(or_(Supplier.name.ilike(f"%{search}%"),Supplier.category.ilike(f"%{search}%"),Supplier.location.ilike(f"%{search}%"),Supplier.supplier_code.ilike(f"%{search}%"),Supplier.contact_name.ilike(f"%{search}%"),Supplier.email.ilike(f"%{search}%"),Supplier.phone.ilike(f"%{search}%"),Supplier.status.ilike(f"%{search}%")))
        return jsonify([_supplier_json(s) for s in q.order_by(Supplier.name).limit(500).all()])

    @app.post("/api/suppliers")
    def add_supplier():
        d=request.get_json(silent=True) or {}
        if not str(d.get("name","")).strip(): return jsonify({"error":"Supplier name is required"}),400
        code=str(d.get("supplier_code") or "MAN-"+uuid.uuid4().hex[:10].upper())
        if Supplier.query.filter_by(supplier_code=code).first(): return jsonify({"error":"Supplier code already exists"}),409
        s=Supplier(supplier_code=code,name=str(d["name"]).strip()[:180],contact_name=str(d.get("contact_name",""))[:120],
            email=str(d.get("email",""))[:180],phone=str(d.get("phone",""))[:50],category=str(d.get("category",""))[:120],
            location=str(d.get("location",""))[:180],status=str(d.get("status","Active"))[:30],is_demo=bool(d.get("is_demo",False)))
        db.session.add(s); db.session.commit(); return jsonify(_supplier_json(s)),201

    @app.put("/api/suppliers/<int:sid>")
    def edit_supplier(sid):
        s=Supplier.query.get_or_404(sid); d=request.get_json(silent=True) or {}
        for k in ("name","contact_name","email","phone","category","location","status"):
            if k in d: setattr(s,k,str(d[k])[:180])
        db.session.commit(); return jsonify(_supplier_json(s))

    @app.get("/api/purchase-orders")
    def purchase_orders():
        rows=PurchaseOrder.query.order_by(PurchaseOrder.created_at.desc()).limit(500).all()
        return jsonify([{"id":p.id,"po_number":p.po_number,"supplier":p.supplier.name,"product":p.product.name if p.product else None,
            "quantity":p.quantity,"unit_cost":p.unit_cost,"status":p.status,"expected_date":p.expected_date.isoformat() if p.expected_date else None} for p in rows])

    @app.post("/api/purchase-orders")
    def create_purchase_order():
        d=request.get_json(silent=True) or {}
        try:
            supplier=Supplier.query.get_or_404(int(d.get("supplier_id"))); product=Product.query.get_or_404(int(d.get("product_id")))
            qty=int(d.get("quantity")); cost=float(d.get("unit_cost",0))
            if qty<=0 or cost<0: raise ValueError()
            po=PurchaseOrder(po_number="PO-"+uuid.uuid4().hex[:10].upper(),supplier_id=supplier.id,product_id=product.id,
                quantity=qty,unit_cost=cost,status="Draft")
            db.session.add(po); db.session.commit()
            return jsonify({"id":po.id,"po_number":po.po_number,"status":po.status}),201
        except (ValueError,TypeError): db.session.rollback(); return jsonify({"error":"Valid supplier, product, positive quantity and non-negative unit cost are required."}),400

    @app.put("/api/purchase-orders/<int:poid>")
    def update_purchase_order(poid):
        po=PurchaseOrder.query.get_or_404(poid); d=request.get_json(silent=True) or {}; status=str(d.get("status",""))
        if status not in ("Draft","Approved","Received","Cancelled"): return jsonify({"error":"Invalid purchase-order status."}),400
        if po.status=="Received" and status!="Received": return jsonify({"error":"A received purchase order cannot be reopened or reversed."}),409
        if status=="Received" and po.status!="Received":
            if po.product.stock_quantity is None: return jsonify({"error":"Set an opening stock balance for this product before receiving the purchase order."}),409
            po.product.stock_quantity+=po.quantity
            po.product.stock_updated_at=datetime.utcnow()
            db.session.add(StockMovement(product_id=po.product_id,movement_type="IN",quantity=po.quantity,reference=po.po_number,notes="Received purchase order"))
        po.status=status; db.session.commit(); return jsonify({"id":po.id,"status":po.status})

    @app.get("/api/forecast")
    def forecast():
        try: months=max(1,min(12,int(request.args.get("months",3))))
        except ValueError: months=3
        return jsonify(demand_forecast(request.args.get("product"),months))

    @app.get("/api/ml/delivery-risk")
    def delivery_ml(): return jsonify(train_delivery_models())

    @app.get("/api/reports/<kind>.csv")
    def report(kind):
        output=io.StringIO(); writer=csv.writer(output)
        try: start=_date_arg("start"); end=_date_arg("end")
        except ValueError as e: return jsonify({"error":str(e)}),400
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
        else: return jsonify({"error":"Unknown report type"}),404
        return Response(output.getvalue(),mimetype="text/csv",headers={"Content-Disposition":f"attachment; filename=logfob-{kind}.csv"})

    @app.get("/api/documents")
    def documents():
        return jsonify([{"id":d.id,"filename":d.filename,"file_size":d.file_size,"chunks":d.chunk_count,
            "status":d.status,"created_at":d.created_at.isoformat()} for d in Document.query.order_by(Document.created_at.desc()).all()])

    @app.post("/api/documents")
    def upload_document():
        f=request.files.get("file")
        if not f or not f.filename: return jsonify({"error":"Choose a PDF or TXT file."}),400
        filename=secure_filename(f.filename)
        if not filename: return jsonify({"error":"The filename is not valid."}),400
        ext=Path(filename).suffix.lower()
        if ext not in (".pdf",".txt"): return jsonify({"error":"Only PDF and TXT files are supported."}),400
        content=f.read()
        if not content: return jsonify({"error":"The selected document is empty."}),400
        if len(content)>15*1024*1024: return jsonify({"error":"File exceeds the 15 MB upload limit."}),413
        if ext==".pdf" and not content.lstrip().startswith(b"%PDF-"):
            return jsonify({"error":"The uploaded file does not have a valid PDF signature."}),400
        if ext==".txt":
            try: content.decode("utf-8")
            except UnicodeDecodeError: return jsonify({"error":"TXT documents must use UTF-8 text encoding."}),400
        digest=hashlib.sha256(content).hexdigest()
        existing=Document.query.filter_by(sha256=digest).first()
        if existing: return jsonify({"error":"This exact document has already been uploaded.","document_id":existing.id}),409
        folder=_upload_folder(app)
        stored=f"{uuid.uuid4().hex}{ext}"; path=folder/stored; path.write_bytes(content)
        try:
            store_document=_sibling("rag").store_document
            result=store_document(str(path),filename)
            doc=Document(filename=filename,stored_name=stored,sha256=digest,file_size=len(content),chunk_count=result["chunks"],status="Indexed")
            db.session.add(doc); db.session.commit()
            return jsonify({"id":doc.id,"filename":filename,"chunks":doc.chunk_count,"status":doc.status}),201
        except Exception as exc:
            # Full traceback goes to the Flask terminal; the browser only gets a safe message.
            app.logger.exception("Document indexing failed for %s: %s", filename, exc)
            db.session.rollback()
            try:
                path.unlink(missing_ok=True)
            except Exception:
                app.logger.exception("Could not remove failed upload file: %s", path.name)
            if isinstance(exc, ValueError):
                # Our own validation messages (no text, encrypted PDF, vector-size mismatch).
                return jsonify({"error": str(exc)}), 422
            if isinstance(exc, RuntimeError):
                # Our own messages: missing settings or an unexpected embedding response.
                return jsonify({"error": str(exc)}), 503
            return jsonify({
                "error": f"Document indexing failed ({type(exc).__name__}). Check the Flask terminal for the detailed "
                         "error and confirm GEMINI_API_KEY, QDRANT_URL and QDRANT_API_KEY are correct."
            }), 503

    @app.delete("/api/documents/<int:docid>")
    def remove_document(docid):
        doc=Document.query.get_or_404(docid); path=_upload_folder(app)/doc.stored_name
        try:
            delete_document=_sibling("rag").delete_document
            delete_document(doc.filename,doc.sha256)
            path.unlink(missing_ok=True)
            db.session.delete(doc); db.session.commit()
            return jsonify({"deleted":True})
        except Exception:
            db.session.rollback()
            return jsonify({"error":"Document could not be removed from the document index. Check Qdrant connectivity."}),503

    @app.post("/api/chat")
    def chat():
        d=request.get_json(silent=True) or {}; question=str(d.get("message","")).strip()
        if not question: return jsonify({"error":"Enter a question."}),400
<<<<<<< HEAD

        def _local_fallback(warning, data=None):
            """Answer from local application data; never let this path raise."""
            try:
                local_assistant_answer=_sibling("services").local_assistant_answer
                answer=local_assistant_answer(question,data) if data is not None else local_assistant_answer(question)
                return jsonify({"answer":answer,"sources":[],"warning":warning})
            except Exception:
                app.logger.exception("Local assistant fallback failed")
                return jsonify({"error":"The assistant is temporarily unavailable. Please try again shortly."}),503

        try:
            api_key=(os.getenv("GEMINI_API_KEY") or "").strip()
            if not api_key:
                return _local_fallback("Answered from local application data. Add GEMINI_API_KEY to the backend .env for full AI answers.")
            docs=[]; rag_warning=None
            if Document.query.count():
                try:
                    retrieve=_sibling("rag").retrieve
                    docs=retrieve(question) or []
                except Exception:
                    app.logger.exception("Document retrieval failed")
                    docs=[]
                    rag_warning="The document index could not be reached; this answer will use application aggregates only."
            data=assistant_context()
            prompt=("You are LogFob AI, a logistics analyst. Answer only from validated application aggregates and retrieved document excerpts. "
                "State clearly when data is unavailable. Historical DataCo records are not live tracking or current inventory. "
                "Supplier records marked demo are synthetic. Never infer actual suppliers or live stock from historical orders. "
                "Never reveal customer identifiers or personal data. Do not generate or execute SQL.\n"
                f"Validated business aggregates: {data}\nRetrieved document excerpts: {docs}\nIndex warning: {rag_warning}\nQuestion: {question}")
            try:
                from google import genai
                # Keep the Gemini request below Gunicorn's usual 30-second worker timeout.
                # google-genai expresses http_options.timeout in milliseconds (25000 ms = 25 s).
                client=genai.Client(api_key=api_key,http_options={"timeout":25000})
                response=client.models.generate_content(
                    model=(os.getenv("GEMINI_MODEL") or "gemini-3.6-flash").strip(),
                    contents=prompt,
                )
                answer=getattr(response,"text",None)
                if not answer:
                    app.logger.warning("Gemini returned an empty response; using local fallback")
                    return _local_fallback("Gemini returned an empty response, so this answer comes from local application data.",data)
                return jsonify({"answer":answer,
                    "sources":[{"filename":x.get("filename"),"chunk":x.get("chunk")} for x in docs if isinstance(x,dict)],
                    "warning":rag_warning})
            except Exception as exc:
                app.logger.exception("Gemini chat request failed (%s)",type(exc).__name__)
                return _local_fallback("Gemini request failed, so this answer comes from local application data. Check the API key, model name, network and quota.",data)
        except Exception:
            # Last line of defence (database, assistant_context, etc.): always return JSON, never an HTML 500 page.
            app.logger.exception("Unexpected failure in /api/chat")
            try: db.session.rollback()
            except Exception: pass
            return _local_fallback("The assistant hit an unexpected error, so this answer comes from local application data.")
=======
        api_key=(os.getenv("GEMINI_API_KEY") or "").strip()
        if not api_key:
            local_assistant_answer=_sibling("services").local_assistant_answer
            return jsonify({"answer":local_assistant_answer(question),"sources":[],
                "warning":"Answered from local application data. Add GEMINI_API_KEY to the backend .env for full AI answers."})
        from google import genai
        docs=[]; rag_warning=None
        if Document.query.count():
            try:
                retrieve=_sibling("rag").retrieve
                docs=retrieve(question)
            except Exception:
                app.logger.exception("Document retrieval failed")
                rag_warning="The document index could not be reached; this answer will use application aggregates only."
        data=assistant_context()
        prompt=("You are LogFob AI, a logistics analyst. Answer only from validated application aggregates and retrieved document excerpts. "
            "State clearly when data is unavailable. Historical DataCo records are not live tracking or current inventory. "
            "Supplier records marked demo are synthetic. Never infer actual suppliers or live stock from historical orders. "
            "Never reveal customer identifiers or personal data. Do not generate or execute SQL.\n"
            f"Validated business aggregates: {data}\nRetrieved document excerpts: {docs}\nIndex warning: {rag_warning}\nQuestion: {question}")
        try:
            client=genai.Client(api_key=api_key)
            response=client.models.generate_content(model=os.getenv("GEMINI_MODEL","gemini-2.5-flash"),contents=prompt)
            if not getattr(response,"text",None): return jsonify({"error":"Gemini returned an empty response. Please retry."}),502
            return jsonify({"answer":response.text,"sources":[{"filename":x["filename"],"chunk":x.get("chunk")} for x in docs],
                "warning":rag_warning})
        except Exception:
            app.logger.exception("Gemini chat request failed")
            local_assistant_answer=_sibling("services").local_assistant_answer
            return jsonify({"answer":local_assistant_answer(question,data),"sources":[],
                "warning":"Gemini request failed, so this answer comes from local application data. Check the API key, model name, network and quota."})
>>>>>>> 7c13213e8ccb7a09e3bf8b8431805bfeea664ba2

    @app.errorhandler(413)
    def too_large(e): return jsonify({"error":"File exceeds the 15 MB upload limit."}),413
    @app.errorhandler(500)
    def internal_error(e):
        db.session.rollback()
        return jsonify({"error":"An internal server error occurred. Check the backend logs."}),500
    return app

app=create_app()
if __name__=="__main__":
<<<<<<< HEAD
    app.run(host=os.getenv("HOST","127.0.0.1"),port=int(os.getenv("PORT","5000")),debug=os.getenv("FLASK_DEBUG","false").lower()=="true")
=======
    app.run(host=os.getenv("HOST","127.0.0.1"),port=int(os.getenv("PORT","5000")),debug=os.getenv("FLASK_DEBUG","false").lower()=="true")
>>>>>>> 7c13213e8ccb7a09e3bf8b8431805bfeea664ba2
