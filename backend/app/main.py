from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.v1 import admin, auth, sso, sqlsources, devices, dashboard, chat, documents, emails, health, search, sources, users
from app.core.config import get_settings


def create_app() -> FastAPI:
    s = get_settings()

    @asynccontextmanager
    async def lifespan(_app):
        if s.index_background:  # un seul processus serveur : le fil d'indexation vit avec l'application
            from app.services.jobs import runner
            runner.start(s)
            yield
            runner.stop()
        else:
            yield

    app = FastAPI(title="ELYSION", version="1.6.0", lifespan=lifespan, docs_url="/docs" if s.env != "prod" else None, redoc_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "X-Requested-With"])
    @app.middleware("http")
    async def security_headers(request, call_next):
        r = await call_next(request)
        r.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"})
        if request.url.path.startswith("/api/"):
            r.headers["Cache-Control"] = "no-store"
        if s.cookie_secure:
            r.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return r

    app.include_router(health.router, prefix="/api/v1")
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(sso.router, prefix="/api/v1")
    app.include_router(sqlsources.router, prefix="/api/v1")
    app.include_router(devices.router, prefix="/api/v1")
    app.include_router(chat.router, prefix="/api/v1")
    app.include_router(sources.router, prefix="/api/v1")
    app.include_router(documents.router, prefix="/api/v1")
    app.include_router(search.router, prefix="/api/v1")
    app.include_router(emails.router, prefix="/api/v1")
    app.include_router(admin.router, prefix="/api/v1")
    app.include_router(dashboard.router, prefix="/api/v1")
    app.include_router(users.router, prefix="/api/v1")
    return app


def app_factory():
    return create_app()
