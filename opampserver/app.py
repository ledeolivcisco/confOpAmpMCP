import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, WebSocket

from opampserver.admin_api import router as admin_router
from opampserver.config_engine import ConfigEngine
from opampserver.connection import ConnectionManager
from opampserver.pipeline import MessagePipeline
from opampserver.registry import SERVER_CAPABILITIES, AgentRegistry
from opampserver.storage.repository import Repository
from opampserver.transport.http import handle_http_opamp
from opampserver.transport.ws import handle_ws_opamp


class AppContext:
    def __init__(self, repo: Repository, config_engine: ConfigEngine) -> None:
        self.repo = repo
        self.registry = AgentRegistry(repo)
        self.config_engine = config_engine
        self.connection_manager = ConnectionManager()
        self.pipeline = MessagePipeline(self.registry, self.config_engine, repo)
        self.registry_server_capabilities = SERVER_CAPABILITIES


def create_app(
    db_path: str = "opampserver.sqlite3",
    template_path: str = "config/templates.yaml",
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        repo = Repository(db_path)
        await repo.connect()
        config_engine = ConfigEngine(repo, template_path)
        app.state.ctx = AppContext(repo, config_engine)
        yield
        await repo.close()

    app = FastAPI(title="OpAMP Server", lifespan=lifespan)

    @app.post("/v1/opamp")
    async def opamp_http(request: Request):
        return await handle_http_opamp(request)

    @app.websocket("/v1/opamp")
    async def opamp_ws(websocket: WebSocket):
        await handle_ws_opamp(websocket)

    app.include_router(admin_router, prefix="/api")

    return app


app = create_app(
    db_path=os.environ.get("OPAMPSERVER_DB_PATH", "opampserver.sqlite3"),
    template_path=os.environ.get("OPAMPSERVER_CONFIG_PATH", "config/templates.yaml"),
)
