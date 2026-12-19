import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.app import app
from backend.ml import demand_forecast
with app.app_context(): print(json.dumps(demand_forecast(months=3),indent=2))
