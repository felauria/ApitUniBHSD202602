from contextlib import asynccontextmanager

from fastapi import FastAPI
from loguru import logger

from app.api.routes import metrics, registros
from app.core.database import criar_tabelas
from app.core.logging import configurar_logs
from app.core.metrics import middleware_observabilidade

configurar_logs()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Cria a tabela automaticamente ao iniciar a API
    criar_tabelas()
    logger.info("API iniciada")
    yield
    logger.info("API finalizada")


app = FastAPI(
    title="API de Gerenciamento - Projeto A4 (Pacotes + Nginx + Observabilidade)",
    description="FastAPI + SQLite organizada em pacotes, atrás de um proxy reverso Nginx e monitorada com Prometheus e Grafana.",
    version="4.0.0",
    lifespan=lifespan,
)

app.middleware("http")(middleware_observabilidade)

app.include_router(registros.router)
app.include_router(metrics.router)


@app.get("/health", tags=["Infra"])
def health():
    return {"status": "ok"}
