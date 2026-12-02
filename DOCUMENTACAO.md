# Documentação das modificações — branch `multicamadas`

## 1. Fork e execução do código original (branch `main`)

1. Fork do repositório `fvaladares/ApitUniBHSD202602` e clone local.
2. Ao seguir o README, dois problemas impediram a execução direta:
   - **`uvicorn` não estava no `pyproject.toml`.** Correção: `uv add uvicorn`.
   - **O README manda rodar `main:app`, mas o arquivo se chamava `App.py`.** No original é preciso usar `uv run uvicorn App:app --reload`.
3. O passo `uv init` do README não é necessário porque o `pyproject.toml` já existe.
4. Com isso a API subiu e o CRUD funcionou pelo Swagger (`/docs`).

## 2. Refatoração para multicamadas (branch `multicamadas`)

Criada a branch `multicamadas` a partir da `main`. O `App.py` monolítico foi dividido em 4 arquivos:

| Arquivo | Camada | Conteúdo |
|---|---|---|
| `database.py` | Banco de dados | `conectar_banco()` (conexão SQLite) e `criar_tabelas()` |
| `models.py` | Modelos | Classes Pydantic `RegistroBase`, `RegistroCreate`, `RegistroResponse` |
| `repository.py` | Acesso a dados | Todo o SQL do CRUD: `listar`, `buscar_por_id`, `criar`, `atualizar`, `deletar` |
| `main.py` | Rotas | `app = FastAPI()` e os endpoints. Não contém SQL; só chama o `repository` |

Fluxo de uma requisição: `main.py` (rota) → `repository.py` (SQL) → `database.py` (conexão).
Os dados de entrada e saída são validados por `models.py`.

O `App.py` foi substituído pelo `main.py`, que é o nome usado no README, então o comando `uvicorn main:app` passou a funcionar.

## 3. Ajustes adicionais

- **`uvicorn` adicionado ao `pyproject.toml`.** O `uv.lock` não é versionado; o `uv sync` gera esse arquivo automaticamente.
- **`@app.on_event("startup")` foi trocado por `lifespan`.** É a forma atual recomendada pelo FastAPI; a anterior está obsoleta.
- **Validação de título vazio (400) também no `PUT`.** Antes ela só existia no `POST`, e o `PUT` aceitava título em branco.
- **`.gitignore` criado** para não versionar `banco_a3.db`, `__pycache__/`, `.venv/` e `uv.lock`.

## 4. Como executar

```bash
pip install uv
uv sync
uv run uvicorn main:app --reload
```

Swagger: http://127.0.0.1:8000/docs

## 5. Testes realizados

Todos os endpoints foram testados com a API rodando:

| Requisição | Resultado esperado | Obtido |
|---|---|---|
| `POST /registros` válido | 201 | ✅ 201 |
| `POST /registros` com título vazio | 400 | ✅ 400 |
| `GET /registros` | 200 + lista | ✅ 200 |
| `GET /registros/1` | 200 | ✅ 200 |
| `GET /registros/99` (inexistente) | 404 | ✅ 404 |
| `PUT /registros/1` | 200 | ✅ 200 |
| `PUT /registros/99` | 404 | ✅ 404 |
| `PUT /registros/1` com título vazio | 400 | ✅ 400 |
| `DELETE /registros/1` | 200 | ✅ 200 |
| `DELETE /registros/1` de novo | 404 | ✅ 404 |
| `GET /docs` | 200 | ✅ 200 |

---

# Modificações — branch `nginx-proxy`

Criada a partir da `multicamadas`. O tutorial completo está no [README.md](README.md).

## 6. Segmentação em pacotes

| Antes (`multicamadas`) | Depois (`nginx-proxy`) |
|---|---|
| `database.py` | `app/core/database.py` |
| `models.py` | `app/schemas/registro.py` |
| `repository.py` | `app/repositories/registro.py` |
| rotas em `main.py` | `app/api/routes/registros.py` (`APIRouter`) |
| `main.py` | `app/main.py` (só cria o app e registra o router) |

* Cada pasta tem um `__init__.py`, o que a torna um pacote Python.
* Os imports passaram a ser absolutos (`from app.core.database import conectar_banco`).
* O comando de execução mudou para `uv run uvicorn app.main:app --reload`.
* Foi criado o endpoint `GET /health`.

## 7. Nginx como proxy reverso

* `nginx/nginx.conf`: escuta na porta 8080 e repassa para o Uvicorn em `127.0.0.1:8000`, com rate limiting (10 req/s por IP, burst 20, resposta 429), limite de conexões, `client_max_body_size`, cabeçalhos de segurança, `server_tokens off` e erros 429/503 em JSON.
* O Uvicorn roda com `--proxy-headers --forwarded-allow-ips=127.0.0.1` para enxergar o IP real do cliente.
* `.gitignore` atualizado para ignorar os logs e as pastas temporárias em `nginx/logs/`.

---

# Modificações — branch `observabilidade`

Criada a partir da `nginx-proxy`. Os detalhes estão na seção 4 do [README.md](README.md).

## 8. Instrumentação da API

* Dependências novas: `prometheus-client` e `loguru`.
* `app/core/metrics.py`: métricas `http_requests_total`, `http_request_duration_seconds` e `http_requests_in_progress`, mais o middleware que mede cada requisição.
* `app/core/logging.py`: logs no terminal e em JSON (`logs/api.log`), com os logs do Uvicorn redirecionados para o Loguru.
* `app/api/routes/metrics.py`: endpoint `GET /metrics`.
* `app/api/routes/registros.py`: logs de criação, atualização, remoção e falhas.
* `app/core/database.py`: o caminho do banco pode ser definido pela variável `DB_PATH` (usada no Docker).

## 9. Orquestração

* `Dockerfile` e `.dockerignore` da API.
* `docker-compose.yml` com `api`, `nginx`, `prometheus` e `grafana`.
* `nginx/docker.conf`: mesma configuração do proxy, com `upstream` apontando para `api:8000`.
* `monitoring/prometheus/prometheus.yml`: coleta da API a cada 5 s.
* `monitoring/grafana/`: fonte de dados e dashboard provisionados automaticamente.
* `/metrics` bloqueado no Nginx (local e Docker).

## 10. Dashboard e teste de carga

* Dashboard "API - Observabilidade" com os painéis de vazão, taxa de erros (4xx e 5xx) e latência média.
* `scripts/teste_carga.py` para gerar tráfego.
