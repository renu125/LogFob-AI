from flask import Blueprint, jsonify, request
from .common import dashboard_data, train_delivery_models, demand_forecast, error, _date_arg

bp = Blueprint("analytics", __name__)

@bp.get("/api/dashboard")
def dashboard():
    try: return jsonify(dashboard_data(_date_arg("start"),_date_arg("end"),request.args.get("category") or None))
    except ValueError as e: return error(str(e),400)

@bp.get("/api/analytics")
def analytics():
    try: data=dashboard_data(_date_arg("start"),_date_arg("end"),request.args.get("category") or None)
    except ValueError as e: return error(str(e),400)
    return jsonify(data)

@bp.get("/api/forecast")
def forecast():
    try: months=max(1,min(12,int(request.args.get("months",3))))
    except ValueError: months=3
    return jsonify(demand_forecast(request.args.get("product"),months))

@bp.get("/api/ml/delivery-risk")
def delivery_ml(): return jsonify(train_delivery_models())
