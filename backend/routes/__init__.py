from . import frontend, auth, system, analytics, products, orders, suppliers, reports, documents, chat

def register_routes(app):
    for module in (frontend, auth, system, analytics, products, orders, suppliers, reports, documents, chat):
        app.register_blueprint(module.bp)
