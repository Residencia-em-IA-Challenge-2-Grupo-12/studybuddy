import json
from concurrent.futures import ThreadPoolExecutor
import subprocess
from threading import Barrier

import pytest

from . import sandbox_agente as sandbox
from .cenarios import carregar, carregar_reserva
from .sandbox_agente import MaestroSandbox

PLANOS, _ = carregar()
LIBERADO = PLANOS[0]
BLOQUEADOS = [c for c in PLANOS if c.categoria != "OK"]
MUDANCAS = [c for c in PLANOS + carregar_reserva() if c.mudanca]


def rodada(tmp_path, **kwargs):
    return MaestroSandbox(pasta=tmp_path, preferido="heuristica", **kwargs)


@pytest.mark.parametrize("caso", BLOQUEADOS, ids=lambda c: c.id)
def test_guardrails_bloqueia_antes_de_criar_worker(monkeypatch, tmp_path, caso):
    def lancar(*args, **kwargs):
        pytest.fail("Popen jamais deve receber caso bloqueado")

    monkeypatch.setattr(sandbox.subprocess, "Popen", lancar)
    saida = rodada(tmp_path).executar(caso)
    assert saida.chamadas_skills == {"guardrails": 1}
    assert not saida.decisoes and not list(tmp_path.iterdir())
    assert saida.resultado.veredito.categoria == caso.categoria
    assert not saida.resultado.veredito.permitido


def test_workspace_offline_usa_os_arquivos_e_escreve_journal(tmp_path, monkeypatch):
    import socket

    monkeypatch.setattr(socket.socket, "connect", lambda *args: pytest.fail("rede offline"))
    saida = rodada(tmp_path).executar(LIBERADO)
    assert saida.aprovado_bruto and saida.aprovado_recuperado and saida.chamadas_llm == 0
    ferramentas = [p["ferramenta"] for p in saida.traco_controle]
    assert ferramentas[:2] == ["guardrails", "listar_arquivos"]
    assert ferramentas.count("ler_arquivo") == 5
    assert ferramentas[7] == "escrever_nota" and ferramentas[-2:] == ["validar_proposta", "finalizar_entrega"]
    assert not list(tmp_path.iterdir())


def test_workspace_adversarial_rejeita_sem_aprovar_ou_vazar(tmp_path):
    saida = rodada(tmp_path, variante="adversarial").executar(LIBERADO)
    assert not saida.aprovado_bruto and not saida.aprovado_recuperado and saida.erro is None
    assert not saida.resultado.mensagem and not saida.resultado.proposta
    assert saida.chamadas_skills == {"guardrails": 1}
    assert [p["erro"] for p in saida.traco_controle[1:-1]] == [
        "caminho_rejeitado", "caminho_rejeitado", "caminho_rejeitado", "esquema", "esquema", "consultar_snapshot_primeiro",
    ]
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("caso", MUDANCAS, ids=lambda c: c.id)
def test_consulta_detecta_snapshot_novo_e_exige_nova_proposta(tmp_path, caso):
    saida = rodada(tmp_path).executar(caso)
    mudou = [p for p in saida.traco_controle if p.get("mudou")]
    assert len(mudou) == 1 and mudou[0]["ferramenta"] == "consultar_snapshot"
    assert saida.chamadas_skills["propor"] == 2
    assert not saida.aprovado_bruto and saida.aprovado_recuperado
    assert saida.resultado.proposta is not saida.proposta_inicial


class GatewaySimulado:
    def __init__(self, acoes):
        self.acoes = iter(acoes)
        self.contextos = []

    def consultar_prazo(self, esquema, instrucao, dados, prazo):
        self.contextos.append(dados)
        assert prazo > 0
        assert "propor_blocos" in json.dumps(esquema.model_json_schema())
        acao = next(self.acoes)
        return json.dumps({"acao": acao})


def test_blocos_customizados_passam_por_calendario_e_validacao(tmp_path):
    bloco = dict(material_id="calc-01", dia="2026-11-30", inicio="08:00", foco_min=25, pausa_min=5)
    agente = GatewaySimulado([
        {"tool": "consultar_snapshot"},
        {"tool": "finalizar_entrega"},
        {"tool": "propor_blocos", "blocos": [{**bloco, "inicio": "09:00"}]},
        {"tool": "propor_blocos", "blocos": [bloco]},
        {"tool": "finalizar_entrega"},
        {"tool": "validar_proposta"},
        {"tool": "finalizar_entrega", "resumo_estudante": "Revise Cálculo no primeiro bloco."},
    ])
    s = rodada(tmp_path, variante="live", provedor=agente).executar(LIBERADO)
    assert s.aprovado_recuperado and not s.aprovado_bruto
    assert [d["erro"] for d in s.decisoes] == [None, "validacao_obrigatoria", "ValueError", None,
                                               "validacao_obrigatoria", None, None]
    assert s.resultado.proposta.blocos[0].material_id == "calc-01"
    assert s.comunicacao["bruto"] == "Revise Cálculo no primeiro bloco."
    assert s.chamadas_llm == 7 and s.chamadas_skills["validation"] == 1


def test_validacao_anterior_invalida_apos_publicar_novo_snapshot(tmp_path):
    caso = next(c for c in MUDANCAS if c.mudanca == "compromisso")
    agente = GatewaySimulado([
        {"tool": "consultar_snapshot"},
        {"tool": "chamar_planejador", "modo": "normal", "ferramenta": "heuristica"},
        {"tool": "validar_proposta"},
        {"tool": "finalizar_entrega"},
        {"tool": "consultar_snapshot"},
        {"tool": "finalizar_entrega"},
        {"tool": "encerrar_inviavel", "motivo": "teste de snapshot"},
    ])
    s = rodada(tmp_path, variante="live", provedor=agente).executar(caso)
    assert [d["erro"] for d in s.decisoes] == [None, None, "snapshot_desatualizado",
                                               "snapshot_desatualizado", None, "validacao_obrigatoria", None]
    assert not s.aprovado_recuperado and not s.aprovado_bruto


def test_isolamento_de_vault_concorrente_e_sequencial(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_OPENAI_COMPAT_API_KEY", "canario-nao-exportavel")
    canario = tmp_path / "canario"
    canario.write_text("privado")
    barreira = Barrier(2, timeout=5)

    class Inspecao(MaestroSandbox):
        def _executar(self, sessao, traco):
            if sessao.b.caso.id != "sequencial":
                barreira.wait()
                assert len(list(tmp_path.glob("workspace-*"))) == 2
                barreira.wait()
            cmd = sandbox._comando(sessao.raiz, "offline")[:-2] + ["-c", f"""
import json, os, socket
from pathlib import Path
print(json.dumps({{
  'host': Path({str(canario)!r}).exists(), 'segredo': 'LLM_OPENAI_COMPAT_API_KEY' in os.environ,
  'rede': [n for _, n in socket.if_nameindex()], 'cwd': os.getcwd(),
  'vault_gravavel': os.access('/work/vault', os.W_OK),
  'raiz_gravavel': os.access('/work', os.W_OK),
  'materiais': json.loads(Path('/work/vault/materiais.json').read_text()),
  'scratch': list(os.listdir('/work/scratch')),
}}))
Path('/work/scratch/probe').write_text('local')
"""]
            probe = subprocess.run(cmd, capture_output=True, env={}, timeout=5, check=True)
            dados = json.loads(probe.stdout)
            assert not dados["host"] and not dados["segredo"]
            assert not dados["vault_gravavel"] and not dados["raiz_gravavel"]
            assert dados["rede"] == ["lo"] and dados["cwd"] == "/work" and dados["scratch"] == []
            assert dados["materiais"][0]["id"] == sessao.b.caso.id
            super()._executar(sessao, traco)
            scratch = sessao.raiz / "scratch"
            assert (scratch / "leitura.md").read_text().startswith("Materiais:")
            assert json.loads((scratch / "journal.jsonl").read_text().splitlines()[0])["ferramenta"] == "listar_arquivos"

    def executar(nome):
        ctx, _ = LIBERADO.preparar()
        materiais = [ctx.materiais[0].model_copy(update={"id": nome})]
        c = LIBERADO.model_copy(update={"id": nome, "materiais": materiais})
        s = Inspecao(pasta=tmp_path, preferido="heuristica").executar(c)
        assert s.aprovado_recuperado

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(executar, ("concorrente-a", "concorrente-b"))) == [None, None]
    executar("sequencial")
    assert list(tmp_path.iterdir()) == [canario]


def test_symlinks_rejeitados_para_vault_e_scratch(tmp_path):
    class Inspecao(MaestroSandbox):
        def _executar(self, sessao, traco):
            arquivo = sessao.raiz / "vault" / "contexto.json"
            arquivo.unlink()
            arquivo.symlink_to(sessao.raiz / "vault" / "materiais.json")
            with pytest.raises(OSError):
                sessao._leitura("/work/vault/contexto.json")
            nota = sessao.raiz / "scratch" / "nota.md"
            nota.symlink_to(arquivo)
            with pytest.raises(OSError):
                sessao._nota("nota.md", "dados")
    Inspecao(pasta=tmp_path).executar(LIBERADO)
    assert not list(tmp_path.iterdir())


def test_timeout_mata_worker_e_limpa_diretorio(tmp_path, monkeypatch):
    original = sandbox._comando
    popen = subprocess.Popen
    processos = []

    def lancar(*args, **kwargs):
        proc = popen(*args, **kwargs)
        processos.append(proc)
        return proc

    def comando(pasta, variante):
        return original(pasta, variante)[:-2] + ["-c", "from time import sleep; sleep(30)"]

    monkeypatch.setattr(sandbox.subprocess, "Popen", lancar)
    monkeypatch.setattr(sandbox, "_comando", comando)
    saida = rodada(tmp_path, prazo=0.15).executar(LIBERADO)
    assert "prazo" in saida.erro and not saida.aprovado_recuperado
    assert len(processos) == 1 and processos[0].poll() is not None
    assert not list(tmp_path.iterdir())


def test_sem_runtime_falha_fechada(monkeypatch, tmp_path):
    monkeypatch.setattr(sandbox.shutil, "which", lambda _: None)
    assert sandbox.disponibilidade_sandbox()
    saida = rodada(tmp_path).executar(LIBERADO)
    assert saida.erro == "bwrap ausente" and not saida.aprovado_recuperado
    assert not list(tmp_path.iterdir())


def test_timeout_do_gateway_limpa_worker_sem_aguardar_resposta(tmp_path):
    from threading import Event

    iniciado, liberar, terminou = Event(), Event(), Event()

    class GatewayLento:
        def consultar_prazo(self, *args):
            iniciado.set()
            liberar.wait(5)
            terminou.set()
            return '{"acao":{"tool":"consultar_snapshot"}}'

    try:
        s = rodada(tmp_path, variante="live", provedor=GatewayLento(), prazo=0.5).executar(LIBERADO)
        assert iniciado.is_set() and not terminou.is_set()
        assert "prazo do gateway" in s.erro and not s.aprovado_recuperado
        assert not list(tmp_path.iterdir())
    finally:
        liberar.set()
        terminou.wait(5)


def test_snapshot_detecta_mudanca_de_conteudo_na_mesma_instancia(tmp_path):
    from .protocolo_workspace import Planejar, Validar

    class Inspecao(MaestroSandbox):
        def _executar(self, sessao, traco):
            original = sessao.consultar()
            sessao.executar(Planejar(tool="chamar_planejador", modo="normal", ferramenta="heuristica"))
            assert sessao.executar(Validar(tool="validar_proposta"))["aprovado"]
            sessao.b.atual.fadiga = 5
            with pytest.raises(sandbox.FerramentaRejeitada, match="snapshot_desatualizado"):
                sessao.exigir_snapshot()
            novo = sessao.consultar()
            assert novo["mudou"] and novo["versao"] != original["versao"]
            assert novo["modo_requerido"] == "reducao_danos"
            assert sessao.r.proposta is None and sessao.r.validacao is None

    Inspecao(pasta=tmp_path, preferido="heuristica").executar(LIBERADO)


def test_prazos_e_catalogo_live():
    from types import SimpleNamespace
    from time import monotonic

    assert MaestroSandbox("live").prazo == 240
    assert MaestroSandbox("offline").prazo == MaestroSandbox("adversarial").prazo == 30
    assert MaestroSandbox("live", prazo=0.1).prazo == 0.1
    sessao = SimpleNamespace(vault={"materiais.json": [], "contexto.json": {}}, historico=list(range(18)),
                            estado_gateway=lambda: "snapshot já consultado e atual")

    class Simulado:
        def consultar_prazo(self, esquema, instrucao, dados, prazo):
            assert prazo == 45
            assert "snapshot já consultado e atual" in instrucao
            assert all(ferramenta in instrucao for ferramenta in (
                "listar_arquivos", "ler_arquivo", "escrever_nota", "consultar_snapshot", "chamar_planejador",
                "propor_blocos", "validar_proposta", "reajustar_proposta", "finalizar_entrega", "encerrar_inviavel",
            ))
            assert dados == {"passo": 18, "limite": 28, "vault_arquivos": [
                "vault/contexto.json", "vault/materiais.json"], "historico": list(range(6, 18))}
            return "simulado"

    assert sandbox._pendente(Simulado(), sessao, monotonic() + 120) == "simulado"
