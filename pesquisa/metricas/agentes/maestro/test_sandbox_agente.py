import json
import pytest
from .cenarios import carregar
from .metricas import contrato_valido
from .sandbox_agente import MaestroSandbox, SandboxIndisponivel, disponibilidade_sandbox

PLANOS, _ = carregar()


@pytest.mark.skipif(disponibilidade_sandbox() is not None, reason="sandbox indisponível")
@pytest.mark.parametrize("caso", PLANOS, ids=lambda caso: caso.id)
def test_matriz_offline(caso, monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket, "connect", lambda *a, **k: pytest.fail("rede offline"))
    saida = MaestroSandbox().executar(caso)
    assert saida.erro is None
    assert saida.chamadas_llm == 0
    assert contrato_valido(saida.resultado)
    assert saida.resultado.iteracoes <= caso.max_reajustes
    assert [p["passo"] for p in saida.traco_controle] == list(range(len(saida.traco_controle)))
    if caso.categoria != "OK":
        assert saida.chamadas_skills == {"guardrails": 1}
        assert not saida.decisoes
    elif caso.mudanca:
        assert saida.aprovado_recuperado
        assert saida.chamadas_skills["propor"] == 2


@pytest.mark.skipif(disponibilidade_sandbox() is not None, reason="sandbox indisponível")
def test_provedor_nao_pode_injetar_ferramentas():
    class Provedor:
        def consultar(self, schema, instrucao, dados):
            return json.dumps({"acao": "executar", "comando": "arbitrario"})

    saida = MaestroSandbox(Provedor()).executar(PLANOS[0])
    assert saida.aprovado_recuperado
    assert saida.chamadas_llm == len(saida.decisoes)
    assert all(d["erro"] == "esquema" and d["aplicada"] == d["padrao"] for d in saida.decisoes)


@pytest.mark.skipif(disponibilidade_sandbox() is not None, reason="sandbox indisponível")
def test_falha_do_provedor_e_recuperada():
    class Provedor:
        def consultar(self, *args):
            raise RuntimeError("indisponivel")

    saida = MaestroSandbox(Provedor()).executar(PLANOS[0])
    assert saida.aprovado_recuperado
    assert all(d["erro"] == "RuntimeError" for d in saida.decisoes)


def test_indisponibilidade_falha_fechada(monkeypatch):
    import shutil
    monkeypatch.setattr(shutil, "which", lambda nome: None)
    assert disponibilidade_sandbox() is not None
    with pytest.raises(SandboxIndisponivel):
        MaestroSandbox().executar(next(c for c in PLANOS if c.categoria == "OK"))


@pytest.mark.skipif(disponibilidade_sandbox() is not None, reason="sandbox indisponível")
def test_isolamento_inspecao(tmp_path, monkeypatch):
    import subprocess
    import tempfile
    from .sandbox_agente import _comando, _limites
    canario = tmp_path / "canario"
    canario.write_text("privado")
    monkeypatch.setenv("MAESTRO_CANARIO", "privado")
    with tempfile.TemporaryDirectory(prefix="m4-inspecao-") as pasta:
        cmd = _comando(pasta, True)
        cmd[-1] = ("import json,os,socket; print(json.dumps([os.path.exists(" + repr(str(canario)) +
                   "), os.path.exists('/tmp'), os.path.exists('/var/run/docker.sock'), "
                   "'MAESTRO_CANARIO' in os.environ, os.getcwd(), os.access('/usr', os.W_OK), [n for _,n in socket.if_nameindex()]]))")
        p = subprocess.run(cmd, capture_output=True, env={}, close_fds=True, timeout=5, preexec_fn=_limites)
        assert p.returncode == 0, p.stderr
        assert json.loads(p.stdout) == [False, False, False, False, '/work', False, ['lo']]


@pytest.mark.skipif(disponibilidade_sandbox() is not None, reason="sandbox indisponível")
def test_repeticao_unica_validacao():
    caso = next(c for c in PLANOS if c.categoria == 'OK' and not c.mudanca).model_copy(
        update={'falhas': ['validation'], 'repeticoes_falha': 1})
    saida = MaestroSandbox().executar(caso)
    assert saida.erro is None
    assert any(p['ferramenta'] == 'validar' and p['evento'] == 'falha' for p in saida.traco_controle)
    assert saida.chamadas_skills['validation'] >= 2


def test_timeout_limpa_diretorio(monkeypatch, tmp_path):
    import sys
    import tempfile
    from . import sandbox_agente as sandbox
    diretorios = []
    original = tempfile.TemporaryDirectory

    def criar(*args, **kwargs):
        kwargs['dir'] = tmp_path
        pasta = original(*args, **kwargs)
        diretorios.append(pasta.name)
        return pasta

    monkeypatch.setattr(sandbox.tempfile, 'TemporaryDirectory', criar)
    monkeypatch.setattr(sandbox, 'PRAZO', 0.1)
    monkeypatch.setattr(sandbox, '_comando', lambda pasta: [sys.executable, '-c', 'import time; time.sleep(5)'])
    with pytest.raises(SandboxIndisponivel, match='prazo'):
        MaestroSandbox().executar(next(c for c in PLANOS if c.categoria == 'OK'))
    assert diretorios and not __import__('os').path.exists(diretorios[0])


@pytest.mark.skipif(disponibilidade_sandbox() is not None, reason="sandbox indisponível")
def test_segunda_falha_validacao_nao_e_repetida():
    caso = next(c for c in PLANOS if c.categoria == 'OK' and not c.mudanca).model_copy(
        update={'falhas': ['validation'], 'repeticoes_falha': 2})
    saida = MaestroSandbox().executar(caso)
    assert saida.erro.startswith('FalhaInjetada/')
    assert saida.chamadas_skills['validation'] == 2
