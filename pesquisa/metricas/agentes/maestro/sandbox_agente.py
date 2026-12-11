"""M4: broker confiável e worker persistente em namespaces Bubblewrap."""
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict
from .arquiteturas import Experimento, Fluxo
from .fsm_engine import LimitePassos

MAX = 16384
PRAZO = 15.0
WORKER = Path(__file__).with_name('worker_maestro.py').resolve()


class Acao(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    acao: Literal['ler', 'planejar', 'validar', 'reajustar', 'reduzir', 'entregar', 'encerrar']


class SandboxIndisponivel(RuntimeError):
    pass


def _limites():
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1024 * 1024, 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024, 256 * 1024 * 1024))


def _comando(pasta, probe=False):
    bwrap = shutil.which('bwrap')
    if not bwrap:
        raise SandboxIndisponivel('bwrap ausente')
    cmd = [bwrap, '--unshare-all', '--unshare-net', '--die-with-parent', '--new-session', '--cap-drop', 'ALL',
           '--ro-bind', '/usr/bin/python3', '/usr/bin/python3',
           '--ro-bind', '/usr/lib', '/usr/lib', '--ro-bind-try', '/usr/lib64', '/usr/lib64',
           '--symlink', 'usr/lib', '/lib',
           '--symlink', 'usr/lib64', '/lib64', '--dev', '/dev',
           '--bind', pasta, '/work', '--chdir', '/work', '--clearenv',
           '--setenv', 'PATH', '/usr/bin', '--setenv', 'PYTHONNOUSERSITE', '1']
    if probe:
        return cmd + ['--remount-ro', '/', '/usr/bin/python3', '-I', '-c', 'print("ok")']
    return cmd + ['--ro-bind', str(WORKER), '/worker.py', '--remount-ro', '/', '/usr/bin/python3', '-I', '/worker.py']


def disponibilidade_sandbox() -> str | None:
    """None significa que o runtime mínimo iniciou; caso contrário, motivo resumido."""
    try:
        with tempfile.TemporaryDirectory(prefix='maestro-probe-') as pasta:
            p = subprocess.run(_comando(pasta, True), stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={},
                               close_fds=True, timeout=3, preexec_fn=_limites)
            if p.returncode or p.stdout != b'ok\n':
                return 'bwrap nao iniciou o sandbox'
    except (OSError, subprocess.SubprocessError, SandboxIndisponivel) as exc:
        return f'{type(exc).__name__}: {exc}'
    return None


def _observacao(f, b, r):
    contexto = None
    if r.contexto is not None:
        ctx = r.contexto
        contexto = dict(cronotipo=ctx.cronotipo, checkin=ctx.checkin.model_dump(), fadiga=ctx.fadiga,
                        humor=ctx.humor, janelas_livres=len(ctx.livres), compromissos=len(ctx.ocupados),
                        demanda_min=sum(round(m.horas_estimadas * 60) for m in ctx.materiais),
                        materiais=len(ctx.materiais), teto_min=b.restricoes.teto_semanal_min,
                        duracao_min=b.restricoes.duracao_bloco_min)
    plano = None
    if r.proposta is not None:
        plano = dict(modo=r.proposta.modo, blocos=len(r.proposta.blocos), deficit_min=r.proposta.deficit_min,
                     foco_min=sum(x.foco_min for x in r.proposta.blocos), fora_da_grade=len(r.proposta.fora_da_grade))
    return dict(tipo='observacao', leitura=contexto, grade=plano, contexto=r.contexto is not None,
                proposta=r.proposta is not None, contexto_alterado=f.snapshot is not b.atual,
                validacao=r.validacao is not None, aprovado=bool(r.aprovado),
                pode_reajustar=r.iteracoes < b.caso.max_reajustes and not b.degradou,
                pode_reduzir=bool(f.pode_reduzir()) if r.validacao is not None else False,
                iteracoes=r.iteracoes, max_reajustes=b.caso.max_reajustes,
                violacoes=[v.regra[:80] for v in r.validacao.violacoes[:32]] if r.validacao else [])


def _permitidas(o):
    if not o['contexto']: return ['ler']
    if not o['proposta'] or o['contexto_alterado']: return ['planejar']
    if not o['validacao']: return ['validar']
    if o['aprovado']: return ['entregar']
    return ([x for x, ok in [('reajustar', o['pode_reajustar']), ('reduzir', o['pode_reduzir'])] if ok]
            or ['encerrar'])


class _Canal:
    def __init__(self, proc, fim):
        self.proc, self.fim, self.buffer = proc, fim, b''
        self.sel = selectors.DefaultSelector()
        self.sel.register(proc.stdout, selectors.EVENT_READ)

    def enviar(self, obj):
        data = json.dumps(obj, ensure_ascii=True).encode() + b'\n'
        if len(data) > MAX or time.monotonic() >= self.fim:
            raise SandboxIndisponivel('limite de protocolo ou tempo')
        try:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise SandboxIndisponivel('worker encerrou') from exc

    def receber(self):
        while b'\n' not in self.buffer:
            restante = self.fim - time.monotonic()
            if restante <= 0 or not self.sel.select(restante):
                raise SandboxIndisponivel('prazo do worker excedido')
            bloco = os.read(self.proc.stdout.fileno(), MAX + 1)
            if not bloco:
                raise SandboxIndisponivel('worker encerrou')
            self.buffer += bloco
            if len(self.buffer) > MAX:
                raise SandboxIndisponivel('resposta grande')
        linha, self.buffer = self.buffer.split(b'\n', 1)
        try:
            valor = json.loads(linha)
            if not isinstance(valor, dict): raise ValueError()
            return valor
        except (ValueError, UnicodeError) as exc:
            raise SandboxIndisponivel('resposta invalida') from exc


def _consultar(provedor, dados, fim):
    # O gateway não transmite credenciais ao worker. Uma chamada bloqueada não impede limpeza.
    resultado = []
    def executar():
        try:
            resultado.append((provedor.consultar(Acao, 'Escolha uma ação permitida.', dados), None))
        except Exception as exc:
            resultado.append((None, type(exc).__name__))
    t = threading.Thread(target=executar, daemon=True)
    t.start()
    t.join(max(0, fim - time.monotonic()))
    if t.is_alive():
        raise SandboxIndisponivel('prazo do provedor excedido')
    return resultado[0]


class MaestroSandbox(Experimento):
    nome = 'M4-Sandbox'
    limite = 32

    def __init__(self, provedor=None):
        self.provedor = provedor

    def planejar(self, b, r, traco):
        f = Fluxo(b, r)
        liberado = f.guarda()
        traco.append(dict(passo=0, ferramenta='guardrails', evento='liberado' if liberado else 'bloqueado'))
        if not liberado: return r
        fim = time.monotonic() + PRAZO
        with tempfile.TemporaryDirectory(prefix='maestro-m4-') as pasta:
            try:
                proc = subprocess.Popen(_comando(pasta), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, env={}, close_fds=True,
                                        preexec_fn=_limites, bufsize=0)
            except OSError as exc:
                raise SandboxIndisponivel('falha ao iniciar bwrap') from exc
            try:
                canal = _Canal(proc, fim)
                canal.enviar({'tipo': 'inicio'})
                if canal.receber() != {'tipo': 'pronto'}: raise SandboxIndisponivel('inicio invalido')
                falhas_validacao = 0
                for passo in range(1, self.limite + 1):
                    obs = _observacao(f, b, r)
                    permitidas = _permitidas(obs)
                    canal.enviar(obs)
                    if canal.receber() != {'tipo': 'escolher', 'permitidas': permitidas, 'padrao': permitidas[0]}:
                        raise SandboxIndisponivel('escolha fora do protocolo')
                    padrao = permitidas[0]
                    bruto, erro = None, None
                    if self.provedor is not None:
                        b.llm += 1
                        bruto, erro = _consultar(self.provedor, {'permitidas': permitidas, 'padrao': padrao, 'observacao': obs}, fim)
                    if self.provedor is None:
                        acao = padrao
                    elif erro:
                        acao = padrao
                    else:
                        try:
                            if not isinstance(bruto, str) or len(bruto.encode()) > MAX: raise ValueError()
                            acao = Acao.model_validate_json(bruto).acao
                            if acao not in permitidas: erro = 'fora_das_acoes_permitidas'
                        except Exception:
                            acao, erro = padrao, 'esquema'
                    aplicada = padrao if erro else acao
                    b.decisoes.append(dict(fase='agente', permitidas=permitidas[:], padrao=padrao,
                                           bruta=bruto if isinstance(bruto, str) and len(bruto.encode()) <= MAX else None,
                                           aplicada=aplicada, erro=erro))
                    canal.enviar({'tipo': 'escolha', 'acao': aplicada})
                    if canal.receber() != {'tipo': 'executar', 'acao': aplicada}:
                        raise SandboxIndisponivel('acao invalida')
                    evento = 'ok'
                    if aplicada == 'ler':
                        try: f.research()
                        except Exception:
                            f.carregar_cache()
                            evento = 'cache'
                        f.diretiva()
                    elif aplicada == 'planejar':
                        if obs['contexto_alterado']:
                            f.atualizar()
                            f.diretiva()
                        f.propor()
                    elif aplicada == 'validar':
                        try:
                            f.validar()
                            falhas_validacao = 0
                        except Exception:
                            falhas_validacao += 1
                            if falhas_validacao > 1: raise
                            evento = 'falha'
                    elif aplicada == 'reajustar': f.reajustar()
                    elif aplicada == 'reduzir':
                        f.reduzir()
                        r.proposta = r.validacao = None
                    elif aplicada == 'entregar':
                        try: f.justificar()
                        except Exception: evento = 'justificativa_padrao'
                        try: f.comunicar()
                        except Exception:
                            f.mensagem_padrao()
                            evento = 'mensagem_padrao'
                    else: f.mensagem_padrao()
                    traco.append(dict(passo=passo, ferramenta=aplicada, evento=evento))
                    canal.enviar({'tipo': 'resultado', 'evento': evento})
                    if aplicada in ('entregar', 'encerrar'):
                        if canal.receber() != {'tipo': 'fim'}: raise SandboxIndisponivel('fim invalido')
                        return r
                raise LimitePassos('M4')
            finally:
                if 'canal' in locals():
                    canal.sel.close()
                proc.kill()
                proc.wait()
                proc.stdin.close()
                proc.stdout.close()
