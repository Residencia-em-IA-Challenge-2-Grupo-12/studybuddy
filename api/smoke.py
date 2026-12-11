"""Smoke da jornada contra a API rodando, com o Ollama e os agentes reais ([8.12], [19.8]). Fora do CI.

    make smoke                          # API em http://localhost:8000
    API_URL=http://outra:8000 make smoke

Cria uma conta descartável, percorre onboarding, check-in, materiais, metas semanais, plano pelo Maestro,
confirmação, conclusão de sessão, resumo de bem-estar, edição de perfil e uma pergunta ao assistente, e no fim
exclui a conta (nada fica no banco). Sai com 1 no primeiro passo que falhar.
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
        email = f"smoke-{uuid.uuid4().hex[:8]}@exemplo.org"
        s = passo("cadastro", c, "POST", "/conta/cadastro", json={
            "email": email, "senha": senha, "nome": "Smoke",
            "consentimento": True, "termo_versao": termo["versao"]})
        c.headers["Authorization"] = f"Bearer {s['token']}"
        try:
            perfil_conta = passo("editar perfil", c, "PUT", "/conta/eu", json={"nome": "Smoke Atualizado"})
            print(f"      conta={perfil_conta['nome']} consentimento_ativo={perfil_conta.get('consentimento_ativo')}")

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

            meta = passo("criar meta semanal", c, "POST", "/fluxo/metas", json={
                "titulo": "Cálculo", "horas_semanais_meta": 4.0, "prioridade": 4})
            passo("atualizar meta semanal", c, "PUT", f"/fluxo/metas/{meta['id']}", json={
                "titulo": "Cálculo", "horas_semanais_meta": 4.5, "prioridade": 4, "concluida": False})
            metas = passo("listar metas", c, "GET", "/fluxo/metas")
            print(f"      metas={len(metas)}")

            plano = passo("plano (Maestro)", c, "POST", "/fluxo/plano", json={"semana_inicio": SEMANA})
            print(f"      aprovado={plano['aprovado']} blocos={len(plano['proposta']['blocos'])} "
                  f"reajustes={plano['iteracoes']} tom={plano['mensagem']['tom']}")
            for e in plano["rastro"]:
                print(f"      - {e['agente']}: {e['acao']} ({e['segundos']:.1f}s)")
            if plano["aprovado"]:
                passo("confirmar", c, "POST", "/fluxo/confirmar", json={"proposta": plano["proposta"]})
                blocos = plano["proposta"]["blocos"]
                if blocos:
                    primeiro = blocos[0]
                    passo("concluir sessao", c, "POST", "/fluxo/sessoes/concluir", json={
                        "material_id": primeiro["material_id"],
                        "dia": primeiro["dia"],
                        "minutos_estudados": primeiro.get("foco_min", 50),
                        "planejado_min": primeiro.get("foco_min", 50),
                        "bloco_ocorrencia_id": primeiro["id"],
                        "tecnica": primeiro.get("tecnica", ""),
                        "concluido": True,
                    })
                    hist = passo("listar historico", c, "GET", "/fluxo/historico", params={"semana_inicio": SEMANA})
                    print(f"      historico={len(hist)}")

            resumo = passo("resumo bem-estar", c, "GET", "/fluxo/bem-estar/resumo", params={"semana_inicio": SEMANA})
            print(f"      checkins={resumo['total_checkins']} sessoes={resumo['sessoes_concluidas']}/{resumo['sessoes_planejadas']} sono_medio={resumo['sono_medio_h']}")

            passo("remover meta semanal", c, "DELETE", f"/fluxo/metas/{meta['id']}")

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
