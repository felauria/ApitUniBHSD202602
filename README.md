# API RESTful (FastAPI + SQLite) em pacotes, atrás de um proxy reverso Nginx

> ✅ **Branch `nginx-proxy`:** continuação da branch `multicamadas`. Aqui o código foi **segmentado em pacotes por responsabilidade** e a API passou a ser publicada **atrás do Nginx** (proxy reverso com rate limiting). O histórico da refatoração anterior está em **[DOCUMENTACAO.md](DOCUMENTACAO.md)**.

**Equipe:** _(preencher com o nome dos integrantes)_

API educacional em Python com **FastAPI**, **Uvicorn** e **SQLite**, que implementa um CRUD de `registros`.

## Sumário

1. [Estrutura do projeto em pacotes](#1-estrutura-do-projeto-em-pacotes)
2. [Executar só a API (sem Nginx)](#2-executar-só-a-api-sem-nginx)
3. [Mini tutorial: configurando o Nginx como proxy reverso](#3-mini-tutorial-configurando-o-nginx-como-proxy-reverso)
4. [Endpoints](#4-endpoints)
5. [Referências](#5-referências)

---

## 1. Estrutura do projeto em pacotes

```text
ApitUniBHSD202602/
├── app/
│   ├── __init__.py
│   ├── main.py                 # Ponto de entrada: cria o FastAPI, ciclo de vida e registro das rotas
│   ├── core/
│   │   ├── __init__.py
│   │   └── database.py         # Infraestrutura: conexão SQLite e criação das tabelas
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
│           └── registros.py    # Endpoints HTTP do recurso Registro (APIRouter)
├── nginx/
│   ├── nginx.conf              # Configuração do Nginx (proxy reverso + rate limiting)
│   └── logs/                   # Logs e arquivos temporários do Nginx (não versionados)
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

---

## 4. Endpoints

| Método e rota | Descrição | Status |
|---|---|---|
| `POST /registros` | Cria um registro | 201, 400 |
| `GET /registros` | Lista todos os registros | 200 |
| `GET /registros/{id}` | Busca um registro | 200, 404 |
| `PUT /registros/{id}` | Atualiza um registro | 200, 400, 404 |
| `DELETE /registros/{id}` | Remove um registro | 200, 404 |
| `GET /health` | Verificação de saúde | 200 |

Via Nginx, todas as rotas também podem responder **429** (limite de taxa) e **503** (API indisponível).

---

## 5. Referências

* [NGINX Reverse Proxy Guide](https://docs.nginx.com/nginx/admin-guide/web-server/reverse-proxy/)
* [NGINX Rate Limiting](https://blog.nginx.org/blog/rate-limiting-nginx)
* [FastAPI: Behind a Proxy](https://fastapi.tiangolo.com/advanced/behind-a-proxy/)
* [FastAPI: Server Workers](https://fastapi.tiangolo.com/deployment/server-workers/)
* TANENBAUM, A. S.; VAN STEEN, M. *Sistemas Distribuídos: Princípios e Paradigmas* (capítulos sobre arquitetura de software, middleware e servidores proxy).
