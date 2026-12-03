import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

_ROOT = Path(__file__).parent
os.environ.setdefault("CHAINLIT_APP_ROOT", str(_ROOT))
os.environ.setdefault("CHAINLIT_NO_TELEMETRY", "true")
os.environ.setdefault("CHAINLIT_AUTH_COOKIE_NAME", "synapseiq_session")

from chainlit.utils import mount_chainlit
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers

from agent.api import router
from agent.gateway import ServiceError
from agent.runtime import open_experience

_runtime = None


def experience():
    if _runtime is None:
        raise RuntimeError("Experience has not started.")
    return _runtime


@asynccontextmanager
async def lifespan(app):
    global _runtime
    secret = os.getenv("CHAINLIT_AUTH_SECRET", "")
    if not secret or (os.getenv("SYNAPSEIQ_UI_AUTH", "entra") == "entra" and len(secret.encode()) < 32):
        raise RuntimeError("Set CHAINLIT_AUTH_SECRET to a strong random value.")
    async with open_experience() as _runtime:
        app.state.experience = _runtime
        try:
            if app.state.teams:
                await app.state.teams.initialize()
            yield
        finally:
            _runtime = None


class BrowserOrigin:
    def __init__(self, app):
        self.app = app
        parts = urlsplit(os.getenv("CHAINLIT_URL", ""))
        self.origin = f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else None

    async def __call__(self, scope, receive, send):
        if scope["type"] in {"http", "websocket"} and scope["path"].startswith(("/chat/", "/workspace/")):
            headers = Headers(scope=scope)
            scheme = {"ws": "http", "wss": "https"}.get(scope["scheme"], scope["scheme"])
            same_origin = self.origin or f"{scheme}://{headers.get('host', '')}"
            origin = headers.get("origin")
            if origin and origin != same_origin:
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await JSONResponse({"detail": "Cross-origin browser request rejected."}, status_code=403)(
                        scope, receive, send
                    )
                return
        await self.app(scope, receive, send)


def build_app():
    app = FastAPI(title="SynapseIQ", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(BrowserOrigin)

    @app.exception_handler(ServiceError)
    async def service_error(request: Request, exc: ServiceError):
        return JSONResponse({"error": {"code": exc.code, "message": exc.message, "details": exc.details}},
                            status_code=exc.status)

    app.include_router(router)

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    from integrations.routes import install, install_powerbi
    install(app, experience)
    install_powerbi(app)
    from integrations.teams import install_teams
    app.state.teams = install_teams(app, experience)
    from ui.web import install_web
    install_web(app)
    mount_chainlit(app, target=str(_ROOT / "chainlit_app.py"), path="/chat")
    return app


def main():
    # Chainlit callbacks share this runtime even when the module is executed via -m.
    import sys

    import uvicorn
    sys.modules.setdefault("ui.serve", sys.modules[__name__])
    uvicorn.run(build_app(), host=os.getenv("SYNAPSEIQ_UI_HOST", "127.0.0.1"),
                port=int(os.getenv("SYNAPSEIQ_UI_PORT", "8002")))


if __name__ == "__main__":
    main()
