# API RESTful (FastAPI + SQLite) em pacotes, atrás de um proxy reverso Nginx e com observabilidade

> ✅ **Branch `observabilidade`:** continuação da branch `nginx-proxy`. Além do código **segmentado em pacotes** e do **Nginx** como proxy reverso, a API agora é **instrumentada** (métricas Prometheus + logs com Loguru) e monitorada por **Prometheus e Grafana**, tudo orquestrado com Docker Compose. Veja a [seção 4](#4-observabilidade-com-prometheus-e-grafana). O histórico das etapas anteriores está em **[DOCUMENTACAO.md](DOCUMENTACAO.md)**.

**Autor:** Felipe Lauria Fialho

API educacional em Python com **FastAPI**, **Uvicorn** e **SQLite**, que implementa um CRUD de `registros`.

## Sumário

1. [Estrutura do projeto em pacotes](#1-estrutura-do-projeto-em-pacotes)
2. [Executar só a API (sem Nginx)](#2-executar-só-a-api-sem-nginx)
3. [Mini tutorial: configurando o Nginx como proxy reverso](#3-mini-tutorial-configurando-o-nginx-como-proxy-reverso)
4. [Observabilidade com Prometheus e Grafana](#4-observabilidade-com-prometheus-e-grafana)
5. [Endpoints](#5-endpoints)
6. [Referências](#6-referências)

---

## 1. Estrutura do projeto em pacotes

```text
ApitUniBHSD202602/
├── app/
│   ├── __init__.py
│   ├── main.py                 # Ponto de entrada: cria o FastAPI, ciclo de vida e registro das rotas
│   ├── core/
│   │   ├── __init__.py
│   │   ├── database.py         # Infraestrutura: conexão SQLite e criação das tabelas
│   │   ├── logging.py          # Configuração dos logs (Loguru)
│   │   └── metrics.py          # Métricas Prometheus + middleware de observabilidade
│   ├── schemas/
│   │   ├── __init__.py
│   │   └── registro.py         # Contratos de dados: modelos Pydantic de entrada/saída
│   ├── repositories/
│   │   ├── __init__.py
│   │   └── registro.py         # Acesso a dados (padrão Repository): todo o SQL do CRUD
│   └── api/
│       ├── __init__.py
│       └── routes/
│           ├── __init__.py
│           ├── metrics.py      # Endpoint GET /metrics
│           └── registros.py    # Endpoints HTTP do recurso Registro (APIRouter)
├── nginx/
│   ├── nginx.conf              # Nginx local (proxy reverso + rate limiting)
│   ├── docker.conf             # Nginx dentro do Docker Compose
│   └── logs/                   # Logs e arquivos temporários do Nginx (não versionados)
├── monitoring/
│   ├── prometheus/             # prometheus.yml
│   └── grafana/                # fonte de dados e dashboard provisionados
├── scripts/
│   └── teste_carga.py          # Gerador de tráfego para o dashboard
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
├── DOCUMENTACAO.md
└── README.md
```

**Fluxo de uma requisição:**

```text
Cliente → Nginx (:8080) → Uvicorn (:8000) → app/main.py → api/routes/registros.py
        → repositories/registro.py → core/database.py → banco_a3.db
```

Os dados que entram e saem são validados pelos modelos de `schemas/registro.py`.

| Pacote | Responsabilidade | Pode importar |
|---|---|---|
| `app.core` | Conexão com o banco e criação das tabelas | nada do projeto |
| `app.schemas` | Formato dos dados (Pydantic) | nada do projeto |
| `app.repositories` | Consultas SQL | `core`, `schemas` |
| `app.api.routes` | Endpoints HTTP e códigos de status | `repositories`, `schemas` |
| `app.main` | Monta a aplicação | `api.routes`, `core` |

O que mudou em relação à branch `multicamadas`:

* `database.py` → `app/core/database.py`
* `models.py` → `app/schemas/registro.py`
* `repository.py` → `app/repositories/registro.py`
* As rotas saíram do `main.py` para `app/api/routes/registros.py`, usando `APIRouter` (`prefix="/registros"`). O `app/main.py` só registra o router com `app.include_router(...)`.
* Os imports passaram a ser absolutos a partir do pacote (`from app.core.database import ...`).
* Foi criado o endpoint `GET /health`, usado para testar se o Nginx está alcançando a API.

---

## 2. Executar só a API (sem Nginx)

Pré-requisitos: **Python 3.12+** e **uv**.

```bash
pip install uv          # instala o uv (só na primeira vez)
uv sync                 # cria o .venv e instala fastapi + uvicorn
uv run uvicorn app.main:app --reload
```

> ⚠️ O comando mudou: agora é **`app.main:app`** (módulo `main` dentro do pacote `app`), e ele deve ser executado **na raiz do projeto**.

Swagger: <http://127.0.0.1:8000/docs>

---

## 3. Mini tutorial: configurando o Nginx como proxy reverso

### 3.1 O que vamos montar

```text
                 porta 8080 (pública)            porta 8000 (só local)
 Navegador  ───────────────────────────▶  Nginx  ──────────────────────▶  Uvicorn / FastAPI
 / App      ◀───────────────────────────         ◀──────────────────────
```

* O cliente **só conversa com o Nginx** (porta 8080).
* O Uvicorn escuta apenas em `127.0.0.1:8000`, então **não pode ser acessado diretamente** de outra máquina.
* O Nginx limita a taxa de requisições por IP, adiciona cabeçalhos de segurança, esconde a sua versão e devolve erros em JSON.

### 3.2 Instalar o Nginx

| Sistema | Comando |
|---|---|
| macOS (Homebrew) | `brew install nginx` |
| Ubuntu / Debian / WSL | `sudo apt update && sudo apt install nginx` |
| Windows | Baixe o zip em <https://nginx.org/en/download.html>, extraia (ex.: `C:\nginx`) e use o `nginx.exe` de lá |

Confira a instalação:

```bash
nginx -v
```

> No Ubuntu o `apt` pode iniciar um Nginx padrão na porta 80. Ele não atrapalha, porque o nosso usa a 8080. Se quiser desligá-lo: `sudo systemctl stop nginx`.

### 3.3 Entender o `nginx/nginx.conf`

O arquivo já está no repositório. Os trechos principais:

**a) Rate limiting (limite de taxa)**

```nginx
limit_req_zone $binary_remote_addr zone=api_limit:10m rate=10r/s;
limit_req_status 429;
```

Cria uma zona de memória que conta as requisições **por IP**: no máximo **10 por segundo**. Quem passar do limite recebe **429 Too Many Requests**.

**b) Upstream (para onde o Nginx repassa)**

```nginx
upstream fastapi_backend {
    server 127.0.0.1:8000;
    keepalive 16;
}
```

É o "endereço interno" da aplicação. Se você adicionar outra linha `server` (ex.: `server 127.0.0.1:8001;`), o Nginx passa a funcionar como **balanceador de carga** (round-robin).

**c) O servidor público**

```nginx
server {
    listen 8080;
    client_max_body_size 1m;                      # corpo máximo de 1 MB
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "DENY" always;
    ...
    location = /metrics {
        return 404;                                   # métricas não ficam públicas
    }

    location / {
        limit_req  zone=api_limit burst=20 nodelay;   # aceita picos de até 20 extras
        limit_conn conn_limit 20;                     # até 20 conexões simultâneas por IP
        proxy_pass http://fastapi_backend;

        proxy_set_header Host              $host:$server_port;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

* `proxy_pass` encaminha a requisição ao Uvicorn.
* Os cabeçalhos `X-Forwarded-*` informam à API o **IP real do cliente** e o protocolo original. Sem eles, o FastAPI veria todas as requisições vindo de `127.0.0.1`.
* `server_tokens off` (no bloco `http`) esconde a versão do Nginx.
* `error_page 429` e `error_page 502 503 504` devolvem respostas em **JSON**, no mesmo padrão da API.

### 3.4 Subir a API atrás do proxy

Abra **dois terminais** na raiz do projeto.

**Terminal 1: API (Uvicorn só em localhost)**

```bash
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1
```

* `--host 127.0.0.1`: a API não fica exposta na rede, só o Nginx a alcança.
* `--proxy-headers --forwarded-allow-ips=127.0.0.1`: o Uvicorn passa a confiar nos cabeçalhos `X-Forwarded-*` **apenas** quando eles vêm do Nginx (localhost). Assim os logs mostram o IP real do cliente.

**Terminal 2: Nginx**

macOS / Linux:

```bash
nginx -p "$PWD/nginx" -c nginx.conf -t     # valida a configuração
nginx -p "$PWD/nginx" -c nginx.conf        # inicia
```

Windows (PowerShell, com o Nginx extraído em `C:\nginx`):

```powershell
C:\nginx\nginx.exe -p "$PWD\nginx" -c nginx.conf -t
start C:\nginx\nginx.exe -ArgumentList '-p', "$PWD\nginx", '-c', 'nginx.conf'
```

> `-p` define a pasta base (`nginx/`) e `-c` o arquivo de configuração dentro dela. Assim o Nginx roda com a configuração do projeto, sem mexer na configuração global do sistema e sem precisar de `sudo`. Logs e PID ficam em `nginx/logs/`.

Comandos úteis:

```bash
nginx -p "$PWD/nginx" -c nginx.conf -s reload   # recarrega após editar o nginx.conf
nginx -p "$PWD/nginx" -c nginx.conf -s stop     # para o Nginx
tail -f nginx/logs/access.log                   # acompanha as requisições
```

### 3.5 Testar

Abra o Swagger **pelo Nginx**: <http://localhost:8080/docs>

Ou pelo terminal:

```bash
# Saúde da API passando pelo proxy
curl -i http://localhost:8080/health
# Note na resposta: "Server: nginx" (sem versão), X-Frame-Options e X-Content-Type-Options

# CRUD
curl -X POST http://localhost:8080/registros \
     -H "Content-Type: application/json" \
     -d '{"titulo": "Primeiro", "descricao": "criado via Nginx"}'
curl http://localhost:8080/registros
```

**Testar o rate limiting** (dispara 60 requisições simultâneas):

```bash
for i in $(seq 1 60); do curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8080/health & done | sort | uniq -c
```

Saída esperada (os números variam um pouco):

```text
  12 200
  48 429
```

**Testar a API fora do ar:** pare o Uvicorn (Ctrl+C no Terminal 1) e rode `curl -i http://localhost:8080/health`. O Nginx responde:

```json
{"detail": "Serviço temporariamente indisponível."}
```

com status **503**, em vez de uma página de erro HTML.

### 3.6 Resultados obtidos

Testes executados com a API atrás do Nginx (porta 8080):

| Requisição (via Nginx) | Esperado | Obtido |
|---|---|---|
| `POST /registros` válido | 201 | ✅ 201 |
| `POST /registros` com título vazio | 400 | ✅ 400 |
| `GET /registros` | 200 | ✅ 200 |
| `GET /registros/1` | 200 | ✅ 200 |
| `GET /registros/99` | 404 | ✅ 404 |
| `PUT /registros/1` | 200 | ✅ 200 |
| `PUT /registros/99` | 404 | ✅ 404 |
| `DELETE /registros/1` | 200 | ✅ 200 |
| `DELETE /registros/1` de novo | 404 | ✅ 404 |
| `GET /docs` e `GET /openapi.json` | 200 | ✅ 200 |
| 60 requisições simultâneas | parte com 429 | ✅ 12 × 200, 48 × 429 |
| Uvicorn desligado | 503 em JSON | ✅ 503 |
| IP do cliente no log do Uvicorn | IP de `X-Forwarded-For` | ✅ |

### 3.7 Problemas comuns

| Sintoma | Causa provável / solução |
|---|---|
| `bind() to 0.0.0.0:8080 failed (Address already in use)` | Já existe algo na porta 8080 (talvez outro Nginx). Pare-o com `-s stop` ou troque o `listen`. |
| `open() ".../logs/error.log" failed` | A pasta `nginx/logs/` não existe. Rode `mkdir -p nginx/logs`. |
| Toda requisição retorna 503 em JSON | O Uvicorn não está rodando em `127.0.0.1:8000`. |
| `ModuleNotFoundError: No module named 'app'` | Rode o Uvicorn **na raiz do projeto**, com `app.main:app`. |
| Mudei o `nginx.conf` e nada aconteceu | Faltou `nginx -p "$PWD/nginx" -c nginx.conf -s reload`. |

### 3.8 Próximos passos (opcional)

* **HTTPS:** adicionar `listen 443 ssl;` com `ssl_certificate` e `ssl_certificate_key` (certificados do Let's Encrypt, em produção).
* **Balanceamento de carga:** subir um segundo Uvicorn na porta 8001 e adicionar `server 127.0.0.1:8001;` no bloco `upstream`.
* **Autenticação básica:** `auth_basic` e `auth_basic_user_file` em rotas administrativas.

## 4. Observabilidade com Prometheus e Grafana

### 4.1 Arquitetura

```text
                    :8080                      rede interna do Docker
 Cliente  ───────────────▶  nginx  ───────────▶  api (FastAPI :8000)
                                                 ├─ middleware: métricas + logs
                                                 ├─ GET /metrics
                                                 └─ logs → terminal e logs/api.log
                                                        ▲
                                                        │ scrape a cada 5 s
                    :9090                               │
 Navegador ──────────────▶  prometheus  ────────────────┘
                                ▲
                                │ consultas PromQL
                    :3000       │
 Navegador ──────────────▶  grafana  (dashboard "API - Observabilidade")
```

| Componente | Papel | Porta |
|---|---|---|
| **API (FastAPI)** | Gera as métricas e os logs de cada requisição e expõe `GET /metrics` | 8000 (só na rede interna do Docker) |
| **Nginx** | Proxy reverso. Bloqueia `/metrics` para o público (responde 404) | 8080 |
| **Prometheus** | Coleta (*pull*) o `/metrics` da API a cada 5 s e guarda as séries temporais | 9090 |
| **Grafana** | Lê o Prometheus e exibe o dashboard | 3000 |

O Prometheus acessa a API **direto pela rede interna** (`api:8000`), sem passar pelo Nginx. Assim, as métricas não ficam expostas para a internet e a coleta não consome o limite de taxa do proxy.

### 4.2 Etapa 1: instrumentação da API

Bibliotecas adicionadas ao `pyproject.toml`: **`prometheus-client`** (métricas) e **`loguru`** (logs).

| Arquivo | O que faz |
|---|---|
| `app/core/metrics.py` | Define as métricas e o middleware que mede **toda** requisição (exceto o próprio `/metrics`) |
| `app/core/logging.py` | Configura o Loguru: logs coloridos no terminal e em **JSON** em `logs/api.log` (rotação a cada 10 MB). Também redireciona os logs do Uvicorn para o Loguru |
| `app/api/routes/metrics.py` | Endpoint `GET /metrics`, no formato texto que o Prometheus entende |
| `app/main.py` | Chama `configurar_logs()`, registra o middleware e o router de métricas |

**Métricas expostas:**

| Métrica | Tipo | Labels | Uso |
|---|---|---|---|
| `http_requests_total` | Counter | `method`, `path`, `status` | Vazão e taxa de erros |
| `http_request_duration_seconds` | Histogram | `method`, `path` | Latência (média e percentis) |
| `http_requests_in_progress` | Gauge | — | Requisições em andamento |

O label `path` usa o **molde da rota** (ex.: `/registros/{registro_id}`), não a URL real (`/registros/42`). Isso evita criar uma série nova para cada id, o que deixaria o Prometheus pesado. Rotas inexistentes aparecem como `nao_mapeada`.

**Logs:** cada requisição gera uma linha com método, caminho, status, tempo em ms e IP do cliente. O nível depende do status: `INFO` (2xx/3xx), `WARNING` (4xx) e `ERROR` (5xx). As rotas também registram criação, atualização, remoção e falhas de banco.

```text
2026-12-02 12:48:26.214 | INFO     | Registro 87 criado
2026-12-02 12:48:26.215 | WARNING  | POST /registros -> 400 em 1.85 ms (cliente 127.0.0.1)
2026-12-02 12:48:55.821 | ERROR    | POST /registros -> 500 em 1.91 ms (cliente 127.0.0.1)
```

Exemplo do `/metrics`:

```text
http_requests_total{method="POST",path="/registros",status="201"} 87.0
http_requests_total{method="GET",path="/registros/{registro_id}",status="404"} 55.0
http_request_duration_seconds_sum{method="GET",path="/registros"} 0.412
http_request_duration_seconds_count{method="GET",path="/registros"} 145.0
```

### 4.3 Etapa 2: orquestração (Docker Compose)

```text
├── Dockerfile                                  # imagem da API
├── docker-compose.yml                          # api + nginx + prometheus + grafana
├── nginx/docker.conf                           # Nginx dentro do Docker (upstream api:8000)
└── monitoring/
    ├── prometheus/prometheus.yml               # alvos de coleta
    └── grafana/
        ├── provisioning/datasources/prometheus.yml   # fonte de dados criada automaticamente
        ├── provisioning/dashboards/dashboards.yml    # onde o Grafana procura dashboards
        └── dashboards/api-observabilidade.json       # o dashboard com os 3 painéis
```

**`monitoring/prometheus/prometheus.yml`**

```yaml
global:
  scrape_interval: 5s

scrape_configs:
  - job_name: "api"
    metrics_path: /metrics
    static_configs:
      - targets: ["api:8000"]
```

`api` é o nome do serviço no `docker-compose.yml`; o Docker resolve esse nome para o IP do contêiner.

**Subir tudo** (no GitHub Codespaces ou em qualquer máquina com Docker):

```bash
docker compose up -d --build
docker compose ps
```

| Serviço | Endereço |
|---|---|
| API (via Nginx) | <http://localhost:8080/docs> |
| Prometheus | <http://localhost:9090> (em *Status → Targets* o job `api` deve estar **UP**) |
| Grafana | <http://localhost:3000> (usuário `admin`, senha `admin`) |

> **No Codespaces:** abra a aba **Portas (Ports)**. As portas 8080, 9090 e 3000 aparecem automaticamente; clique no ícone de globo para abrir cada uma no navegador.

Comandos úteis:

```bash
docker compose logs -f api      # logs da API (Loguru) em tempo real
docker compose down             # para tudo (os dados ficam nos volumes)
docker compose down -v          # para tudo e apaga os dados
```

> **Alternativa: Grafana Cloud.** Em vez do contêiner `grafana`, dá para usar o Grafana Cloud. Nesse caso, o Prometheus local envia as métricas para a nuvem com `remote_write` (URL e token aparecem em *Connections → Prometheus* no Grafana Cloud), e o dashboard é importado pelo arquivo `api-observabilidade.json`.

### 4.4 Etapa 3: dashboard

O dashboard **"API - Observabilidade"** (pasta *API*) é carregado automaticamente quando o Grafana sobe, sem configuração manual. Ele atualiza a cada 5 s e tem três painéis:

| Painel | Consulta PromQL | Unidade |
|---|---|---|
| **Vazão** | `sum(rate(http_requests_total[1m]))` (total) e `sum by (method, path) (rate(http_requests_total[1m]))` (por rota) | req/s |
| **Taxa de erros (4xx e 5xx)** | `100 * (sum(rate(http_requests_total{status=~"4.."}[1m])) or vector(0)) / sum(rate(http_requests_total[1m]))` e a mesma com `5..` | % |
| **Latência média** | `1000 * sum(rate(http_request_duration_seconds_sum[1m])) / sum(rate(http_request_duration_seconds_count[1m]))` | ms |

Como as consultas funcionam:

* `rate(...[1m])` calcula quantas vezes por segundo o contador cresceu no último minuto.
* A **taxa de erros** divide as requisições 4xx (ou 5xx) pelo total. O `or vector(0)` faz a linha mostrar **0%** quando ainda não houve nenhum erro, em vez de "No data".
* A **latência média** é a soma dos tempos dividida pela quantidade de requisições. O resultado é multiplicado por 1000 para aparecer em milissegundos.

> **Uso de IA:** o dashboard foi gerado com apoio de IA a partir da descrição dos três painéis e dos nomes das métricas. Para criar outros, basta descrever o painel desejado e as métricas disponíveis, gerar o JSON e importar em *Dashboards → New → Import*.

Dashboard em funcionamento durante o teste de carga (Docker Compose no macOS):

![Dashboard API - Observabilidade no Grafana](docs/dashboard-grafana.png)

### 4.5 Teste de carga e validação (opcional)

O script `scripts/teste_carga.py` usa só a biblioteca padrão do Python. Ele mistura requisições válidas (200/201), título vazio (400) e ids inexistentes (404):

```bash
python3 scripts/teste_carga.py --duracao 120 --rps 8
```

Parâmetros: `--url` (padrão `http://localhost:8080`), `--duracao` em segundos, `--rps` (requisições por segundo) e `--threads`.

> O Nginx limita cada IP a 10 req/s. Acima disso, as requisições extras recebem **429 do próprio Nginx** e não chegam à API, por isso **não aparecem** no dashboard. Para testar o limite de propósito, use `--rps 30` e veja os 429 na saída do script.

**Resultado do teste realizado** (120 s a 8 req/s, através do Nginx, com `docker compose`):

| Status | Quantidade |
|---|---|
| 200 | 464 (48,5%) |
| 201 | 303 (31,7%) |
| 400 | 81 (8,5%) |
| 404 | 108 (11,3%) |
| **Total** | **956** |

Valores vistos no dashboard durante o teste:

| Painel | Valor |
|---|---|
| Vazão | ~8 req/s no pico, voltando a 0 ao fim do teste |
| Taxa de erros 4xx | entre ~18% e ~25% (400 + 404) |
| Taxa de erros 5xx | 0% |
| Latência média | ~10 a 13 ms (o `POST` é o mais lento, por gravar no banco) |

Com erros 500 provocados de propósito (tabela renomeada no SQLite), a linha de 5xx subiu para ~23%, o que confirma que o painel também detecta erros do servidor.

Validações feitas:

* `GET /metrics` direto na API retorna as métricas; **via Nginx (`:8080/metrics`) retorna 404**, como planejado.
* No Prometheus, os alvos `api` e `prometheus` aparecem como **UP**.
* O `docker-compose.yml` foi validado com `docker compose config` e o `nginx/docker.conf` com `nginx -t`.

---

## 5. Endpoints

| Método e rota | Descrição | Status |
|---|---|---|
| `POST /registros` | Cria um registro | 201, 400 |
| `GET /registros` | Lista todos os registros | 200 |
| `GET /registros/{id}` | Busca um registro | 200, 404 |
| `PUT /registros/{id}` | Atualiza um registro | 200, 400, 404 |
| `DELETE /registros/{id}` | Remove um registro | 200, 404 |
| `GET /health` | Verificação de saúde | 200 |
| `GET /metrics` | Métricas no formato Prometheus (bloqueado no Nginx) | 200 |

Via Nginx, todas as rotas também podem responder **429** (limite de taxa) e **503** (API indisponível).

---

## 6. Referências

* [NGINX Reverse Proxy Guide](https://docs.nginx.com/nginx/admin-guide/web-server/reverse-proxy/)
* [NGINX Rate Limiting](https://blog.nginx.org/blog/rate-limiting-nginx)
* [FastAPI: Behind a Proxy](https://fastapi.tiangolo.com/advanced/behind-a-proxy/)
* [FastAPI: Server Workers](https://fastapi.tiangolo.com/deployment/server-workers/)
* [Prometheus: primeiros passos](https://prometheus.io/docs/prometheus/latest/getting_started/)
* [Prometheus: PromQL básico](https://prometheus.io/docs/prometheus/latest/querying/basics/)
* [prometheus-client (Python)](https://prometheus.github.io/client_python/)
* [Loguru](https://loguru.readthedocs.io/)
* [Grafana: provisionamento](https://grafana.com/docs/grafana/latest/administration/provisioning/)
* TANENBAUM, A. S.; VAN STEEN, M. *Sistemas Distribuídos: Princípios e Paradigmas* (capítulos sobre arquitetura de software, middleware e servidores proxy).
