import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.app import app
from backend.ml import train_delivery_models
with app.app_context(): print(json.dumps(train_delivery_models(),indent=2))
