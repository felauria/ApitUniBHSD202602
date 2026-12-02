import time

from fastapi import Request
from loguru import logger
from prometheus_client import Counter, Gauge, Histogram

REQUISICOES = Counter(
    "http_requests_total",
    "Total de requisições HTTP recebidas pela API.",
    ["method", "path", "status"],
)

LATENCIA = Histogram(
    "http_request_duration_seconds",
    "Tempo de resposta das requisições HTTP, em segundos.",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)

EM_ANDAMENTO = Gauge(
    "http_requests_in_progress",
    "Requisições HTTP sendo processadas no momento.",
)

ROTAS_IGNORADAS = {"/metrics"}


def _rota(request: Request) -> str:
    rota = request.scope.get("route")
    return getattr(rota, "path", "nao_mapeada")


async def middleware_observabilidade(request: Request, call_next):
    if request.url.path in ROTAS_IGNORADAS:
        return await call_next(request)

    EM_ANDAMENTO.inc()
    inicio = time.perf_counter()
    status = 500
    try:
        resposta = await call_next(request)
        status = resposta.status_code
        return resposta
    except Exception:
        logger.exception("Erro não tratado em {} {}", request.method, request.url.path)
        raise
    finally:
        duracao = time.perf_counter() - inicio
        rota = _rota(request)
        REQUISICOES.labels(request.method, rota, str(status)).inc()
        LATENCIA.labels(request.method, rota).observe(duracao)
        EM_ANDAMENTO.dec()

        cliente = request.client.host if request.client else "-"
        nivel = "ERROR" if status >= 500 else "WARNING" if status >= 400 else "INFO"
        logger.bind(
            method=request.method,
            path=request.url.path,
            route=rota,
            status=status,
            duration_ms=round(duracao * 1000, 2),
            client_ip=cliente,
        ).log(
            nivel,
            "{} {} -> {} em {:.2f} ms (cliente {})",
            request.method,
            request.url.path,
            status,
            duracao * 1000,
            cliente,
        )
