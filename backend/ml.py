import pandas as pd, numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score, confusion_matrix
if __package__:
    from .models import Order, db
else:  # Vercel imports the entrypoint as top-level `app`, so there is no parent package.
    from models import Order, db

# These are known at order time. Delivery Status, actual days, ship date and final order status are intentionally excluded.
FEATURES=["scheduled_days","quantity","sales","shipping_mode","category","market","department"]
def train_delivery_models():
    rows=Order.query.with_entities(Order.scheduled_days,Order.quantity,Order.sales,Order.shipping_mode,Order.category,Order.market,Order.department,Order.late_delivery_risk).all()
    df=pd.DataFrame(rows,columns=FEATURES+["target"]).dropna(subset=["target"])
    if len(df)<100: return {"error":"Import the DataCo dataset first; at least 100 labeled rows are required."}
    X=df[FEATURES]; y=df.target.astype(int)
    cats=["shipping_mode","category","market","department"]; nums=["scheduled_days","quantity","sales"]
    pre=ColumnTransformer([("cat",Pipeline([("impute",SimpleImputer(strategy="most_frequent")),("onehot",OneHotEncoder(handle_unknown="ignore"))]),cats),
                           ("num",Pipeline([("impute",SimpleImputer(strategy="median")),("scale",StandardScaler())]),nums)])
    Xtr,Xte,ytr,yte=train_test_split(X,y,test_size=.2,random_state=42,stratify=y)
    results={}
    for name,est in [("logistic_regression",LogisticRegression(max_iter=1000,class_weight="balanced")),
                     ("random_forest",RandomForestClassifier(n_estimators=180,min_samples_leaf=3,class_weight="balanced_subsample",random_state=42,n_jobs=-1))]:
        pipe=Pipeline([("prep",pre),("model",est)]); pipe.fit(Xtr,ytr); pred=pipe.predict(Xte)
        results[name]={"accuracy":round(accuracy_score(yte,pred),4),"precision":round(precision_score(yte,pred,zero_division=0),4),
            "recall":round(recall_score(yte,pred,zero_division=0),4),"f1":round(f1_score(yte,pred,zero_division=0),4),
            "confusion_matrix":confusion_matrix(yte,pred).tolist()}
    return {"rows":len(df),"features_used":FEATURES,"leakage_exclusions":["Delivery Status","Days for shipping (real)","shipping date (DateOrders)","Order Status"],"models":results}

def demand_forecast(product_name=None, months=3):
    q=Order.query
    if product_name: q=q.filter(Order.product_name==product_name)
    rows=q.with_entities(Order.order_date,Order.quantity).all()
    if not rows: return {"forecast":[],"method":"No historical records","message":"No order history found."}
    df=pd.DataFrame(rows,columns=["date","qty"])
    df["month"]=pd.to_datetime(df.date).dt.to_period("M").dt.to_timestamp()
    series=df.groupby("month").qty.sum().sort_index()
    if len(series)<6:
        avg=float(series.tail(3).mean())
        return {"history":[{"month":str(k.date()),"actual":int(v)} for k,v in series.items()],
                "forecast":[{"month":str((series.index[-1]+pd.offsets.MonthBegin(i+1)).date()),"predicted":round(avg)} for i in range(months)],
                "method":"3-month moving-average baseline","note":"Baseline estimate; fewer than six monthly observations are available."}
    data=[]
    for i in range(3,len(series)):
        data.append([series.iloc[i-1],series.iloc[i-2],series.iloc[i-3],i%12,series.iloc[i]])
    arr=np.array(data); model=RandomForestRegressor(n_estimators=150,random_state=42,min_samples_leaf=2)
    model.fit(arr[:,:4],arr[:,4])
    hist=list(series.values); future=[]; last=series.index[-1]
    for i in range(months):
        idx=len(series)+i
        pred=max(0,float(model.predict([[hist[-1],hist[-2],hist[-3],(idx)%12]])[0]))
        future.append({"month":str((last+pd.offsets.MonthBegin(i+1)).date()),"predicted":round(pred)})
        hist.append(pred)
    return {"history":[{"month":str(k.date()),"actual":int(v)} for k,v in series.items()],
            "forecast":future,"method":"RandomForest lag-feature forecast","note":"Model forecast trained on monthly product-quantity history; not a guarantee."}
