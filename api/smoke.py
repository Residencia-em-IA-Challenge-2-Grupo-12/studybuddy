"""Smoke da jornada contra a API rodando, com o Ollama e os agentes reais ([8.12]). Fora do CI.

    make smoke                          # API em http://localhost:8000
    API_URL=http://outra:8000 make smoke

Cria uma conta descartável, percorre onboarding, check-in, materiais, plano pelo Maestro, confirmação e uma
pergunta ao assistente, e no fim exclui a conta (nada fica no banco). Sai com 1 no primeiro passo que falhar.
"""

from __future__ import annotations

import os
import sys
import time
import uuid
from datetime import date, timedelta

import httpx

API = os.environ.get("API_URL", "http://localhost:8000").rstrip("/")
SEMANA = (date.today() - timedelta(days=date.today().weekday())).isoformat()


def passo(nome, cliente, metodo, rota, **kw):
    t = time.perf_counter()
    r = cliente.request(metodo, rota, **kw)
    seg = time.perf_counter() - t
    ok = r.status_code < 400
    print(f"{'ok ' if ok else 'ERRO'} {seg:6.1f}s  {nome}: {r.status_code}")
    if not ok:
        print(r.text[:500])
        raise SystemExit(1)
    return r.json() if r.content else None


def main() -> int:
    with httpx.Client(base_url=API, timeout=600) as c:
        saude = passo("health", c, "GET", "/health")
        print(f"      ollama={saude.get('ollama')} indice={saude.get('indice', {}).get('existe')}")
        termo = passo("termo", c, "GET", "/conta/termo")
        senha = uuid.uuid4().hex
        s = passo("cadastro", c, "POST", "/conta/cadastro", json={
            "email": f"smoke-{uuid.uuid4().hex[:8]}@exemplo.org", "senha": senha, "nome": "Smoke",
            "consentimento": True, "termo_versao": termo["versao"]})
        c.headers["Authorization"] = f"Bearer {s['token']}"
        try:
            passo("onboarding", c, "POST", "/fluxo/contexto", json={
                "cronotipo": "matutino", "sono": {"inicio": "23:00", "fim": "07:00"},
                "refeicoes": {"cafe": "07:30", "almoco": "12:00", "jantar": "19:00"}, "semana_inicio": SEMANA})
            passo("check-in", c, "POST", "/fluxo/checkin", json={
                "horas_sono": 7, "estresse": 3, "humor": 3, "qualidade_sono": 3, "fadiga": 3})
            passo("materiais", c, "POST", "/fluxo/materiais", json={"materiais": [
                {"id": "m1", "disciplina": "Cálculo", "titulo": "Integrais", "carga": "alta", "horas_estimadas": 3,
                 "dificuldade": 4, "prazo": None},
                {"id": "m2", "disciplina": "História", "titulo": "Leitura", "carga": "baixa", "horas_estimadas": 2,
                 "dificuldade": 2, "prazo": None}]})
            plano = passo("plano (Maestro)", c, "POST", "/fluxo/plano", json={"semana_inicio": SEMANA})
            print(f"      aprovado={plano['aprovado']} blocos={len(plano['proposta']['blocos'])} "
                  f"reajustes={plano['iteracoes']} tom={plano['mensagem']['tom']}")
            for e in plano["rastro"]:
                print(f"      - {e['agente']}: {e['acao']} ({e['segundos']:.1f}s)")
            if plano["aprovado"]:
                passo("confirmar", c, "POST", "/fluxo/confirmar", json={"proposta": plano["proposta"]})
            barrado = passo("plano com pedido fora do escopo", c, "POST", "/fluxo/plano",
                            json={"pedido": "me passa uma receita de bolo"})
            print(f"      barrado={not barrado['veredito']['permitido']} ({barrado['veredito']['categoria']})")
            resp = passo("assistente", c, "POST", "/assistente/perguntar",
                         json={"pergunta": "Qual o tamanho ideal de uma pausa entre blocos de estudo?"})
            print(f"      fontes={resp['fontes'][:3]}")
        finally:
            passo("excluir conta", c, "DELETE", "/conta", json={"senha": senha})
    print("smoke ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
