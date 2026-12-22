import os
from flask import Blueprint, jsonify, current_app
from .common import Document, assistant_context, sibling, error, body

bp = Blueprint("chat", __name__)

@bp.post("/api/chat")
def chat():
    d=body(); question=str(d.get("message","")).strip()
    if not question: return error("Enter a question.",400)
    api_key=(os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key:
        local_assistant_answer=sibling("services").local_assistant_answer
        return jsonify({"answer":local_assistant_answer(question),"sources":[],
            "warning":"Answered from local application data. Add GEMINI_API_KEY to the backend .env for full AI answers."})
    from google import genai
    docs=[]; rag_warning=None
    if Document.query.count():
        try:
            retrieve=sibling("rag").retrieve
            docs=retrieve(question)
        except Exception:
            current_app.logger.exception("Document retrieval failed")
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
        if not getattr(response,"text",None): return error("Gemini returned an empty response. Please retry.",502)
        return jsonify({"answer":response.text,"sources":[{"filename":x["filename"],"chunk":x.get("chunk")} for x in docs],
            "warning":rag_warning})
    except Exception:
        current_app.logger.exception("Gemini chat request failed")
        local_assistant_answer=sibling("services").local_assistant_answer
        return jsonify({"answer":local_assistant_answer(question,data),"sources":[],
            "warning":"Gemini request failed, so this answer comes from local application data. Check the API key, model name, network and quota."})
