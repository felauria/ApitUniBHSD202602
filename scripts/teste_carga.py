from __future__ import annotations

import argparse
import json
import random
import threading
import time
import urllib.error
import urllib.request
from collections import Counter


def requisicao(base: str, metodo: str, caminho: str, corpo: dict | None = None) -> int:
    dados = json.dumps(corpo).encode() if corpo is not None else None
    req = urllib.request.Request(base + caminho, data=dados, method=metodo)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def sortear_cenario() -> tuple[str, str, dict | None]:
    sorteio = random.random()
    if sorteio < 0.30:
        return "POST", "/registros", {"titulo": f"Carga {random.randint(1, 9999)}", "descricao": "teste de carga"}
    if sorteio < 0.40:
        return "POST", "/registros", {"titulo": "   "}
    if sorteio < 0.75:
        return "GET", "/registros", None
    if sorteio < 0.90:
        return "GET", f"/registros/{random.randint(1, 50)}", None
    return "GET", f"/registros/{random.randint(100000, 999999)}", None


def main() -> None:
    parser = argparse.ArgumentParser(description="Gera tráfego na API para alimentar o dashboard.")
    parser.add_argument("--url", default="http://localhost:8080", help="Endereço base (padrão: Nginx em :8080)")
    parser.add_argument("--duracao", type=int, default=120, help="Duração do teste em segundos")
    parser.add_argument("--rps", type=float, default=8, help="Requisições por segundo")
    parser.add_argument("--threads", type=int, default=4, help="Quantidade de threads")
    args = parser.parse_args()

    resultados: Counter = Counter()
    trava = threading.Lock()
    fim = time.time() + args.duracao
    intervalo = args.threads / args.rps

    def trabalhador() -> None:
        while time.time() < fim:
            inicio = time.time()
            status = requisicao(args.url, *sortear_cenario())
            with trava:
                resultados[status] += 1
            time.sleep(max(0.0, intervalo - (time.time() - inicio)))

    print(f"Enviando ~{args.rps} req/s para {args.url} durante {args.duracao}s...")
    threads = [threading.Thread(target=trabalhador) for _ in range(args.threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    total = sum(resultados.values())
    print(f"\nTotal de requisições: {total}")
    for status, qtd in sorted(resultados.items()):
        print(f"  {status}: {qtd} ({100 * qtd / total:.1f}%)")


if __name__ == "__main__":
    main()
