from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import registros
from app.core.database import criar_tabelas


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Cria a tabela automaticamente ao iniciar a API
    criar_tabelas()
    yield


app = FastAPI(
    title="API de Gerenciamento - Projeto A4 (Pacotes + Nginx)",
    description="FastAPI + SQLite organizada em pacotes por responsabilidade, publicada atrás de um proxy reverso Nginx.",
    version="3.0.0",
    lifespan=lifespan,
)

app.include_router(registros.router)


@app.get("/health", tags=["Infra"])
def health():
    return {"status": "ok"}
