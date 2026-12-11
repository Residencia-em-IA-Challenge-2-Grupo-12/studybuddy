"""Broker do workspace. Todas as autorizações são verificadas no host."""
import json
import os
from hashlib import sha256
from pathlib import Path, PurePosixPath
from queue import Empty, Queue
import selectors
import shutil
import subprocess
import tempfile
from threading import Thread
from time import monotonic

from pydantic import ValidationError

from . import AQUI
from .arquiteturas import Experimento, Fluxo
from .bancada import FalhaInjetada, exige_descanso
from .ferramentas import _montar, criar_planejador
from .roteadores import LimiteChamadas
from .protocolo_workspace import (
    Acao, EscolhaWorkspace, Encerrar, Escrever, Finalizar, Ler, Listar, Planejar, Propor, Reajustar, Snapshot, Validar,
)

MAX = 65536
PRAZO = 30.0
PRAZO_LIVE = 240.0
PRAZO_HTTP_LIVE = 45.0
LIMITE_PASSOS = 28

CATALOGO = (
    "listar_arquivos: lista o vault; ler_arquivo: lê um arquivo do vault; "
    "escrever_nota: grava uma nota no scratch; consultar_snapshot: obtém calendário e regras atuais; "
    "chamar_planejador: gera uma grade com modo e ferramenta locais; propor_blocos: envia uma grade própria; "
    "validar_proposta: verifica a grade e retorna violações; reajustar_proposta: corrige uma grade reprovada; "
    "finalizar_entrega: entrega a grade validada; encerrar_inviavel: registra a inviabilidade."
)
WORKER = Path(__file__).with_name("worker_maestro.py").resolve()
VARIANTES = {
    "offline": "M4-Workspace-Offline",
    "adversarial": "M4-Workspace-Adversarial",
    "live": "M4-Workspace-Live",
}


class SandboxIndisponivel(RuntimeError):
    pass


class FerramentaRejeitada(ValueError):
    pass


def _comando(pasta, variante):
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise SandboxIndisponivel("bwrap ausente")
    raiz = Path(pasta)
    return [
        bwrap, "--unshare-all", "--unshare-net", "--die-with-parent", "--new-session", "--cap-drop", "ALL",
        "--ro-bind", "/usr/bin/python3", "/usr/bin/python3",
        "--ro-bind", "/usr/lib", "/usr/lib", "--ro-bind-try", "/usr/lib64", "/usr/lib64",
        "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--dev", "/dev",
        "--dir", "/work", "--ro-bind", str(raiz / "vault"), "/work/vault",
        "--bind", str(raiz / "scratch"), "/work/scratch", "--chdir", "/work", "--clearenv",
        "--ro-bind", str(WORKER), "/worker.py", "--remount-ro", "/", "/usr/bin/python3", "-I", "/worker.py", variante,
    ]


def disponibilidade_sandbox() -> str | None:
    return None if shutil.which("bwrap") else "bwrap ausente"


class _Canal:
    def __init__(self, proc, fim):
        self.proc, self.fim, self.buffer = proc, fim, b""
        self.sel = selectors.DefaultSelector()
        self.sel.register(proc.stdout, selectors.EVENT_READ)
        os.set_blocking(proc.stdin.fileno(), False)

    def esperar(self, evento):
        while (restante := self.fim - monotonic()) > 0:
            if any(mascara & evento for _, mascara in self.sel.select(restante)):
                return
        raise SandboxIndisponivel("prazo do worker excedido")

    def enviar(self, obj):
        data = json.dumps(obj, ensure_ascii=True).encode() + b"\n"
        if len(data) > MAX:
            raise SandboxIndisponivel("limite de protocolo")
        self.sel.register(self.proc.stdin, selectors.EVENT_WRITE)
        try:
            while data:
                self.esperar(selectors.EVENT_WRITE)
                try:
                    data = data[os.write(self.proc.stdin.fileno(), data):]
                except BlockingIOError:
                    continue
        finally:
            self.sel.unregister(self.proc.stdin)

    def receber(self):
        while b"\n" not in self.buffer:
            self.esperar(selectors.EVENT_READ)
            bloco = os.read(self.proc.stdout.fileno(), MAX + 1)
            if not bloco:
                raise SandboxIndisponivel("worker encerrou")
            self.buffer += bloco
            if len(self.buffer) > MAX:
                raise SandboxIndisponivel("resposta grande")
        linha, self.buffer = self.buffer.split(b"\n", 1)
        return linha


def _pendente(gateway, sessao, fim, limite=LIMITE_PASSOS):
    """Permite encerrar o processo isolado mesmo com o transporte preso em uma chamada."""
    resultados = Queue(maxsize=1)

    def consultar():
        try:
            bruto = gateway.consultar_prazo(
                EscolhaWorkspace,
                "Planeje no workspace. Escolha uma ferramenta e argumentos por chamada. "
                "O histórico contém as respostas das ferramentas já executadas. Reuse a última versão do "
                "snapshot e consulte novamente quando uma ferramenta disser snapshot_desatualizado. "
                "Com o snapshot em mãos, use o planejador indicado para respeitar a célula do experimento. "
                "Valide a proposta. Se estiver aprovada, finalize; o host confere a versão ao entregar. "
                "Se houver violações, revise a grade ou registre por que não é viável. "
                f"Estado confirmado pelo host: {sessao.estado_gateway()}. Ferramentas: {CATALOGO}",
                {"passo": len(sessao.historico), "limite": limite,
                 "vault_arquivos": sorted(f"vault/{nome}" for nome in sessao.vault),
                 "historico": sessao.historico[-12:]},
                min(PRAZO_HTTP_LIVE, max(0, fim - monotonic())),
            )
            resultados.put((bruto, None))
        except Exception as exc:
            resultados.put((None, exc))

    restante = fim - monotonic()
    if restante <= 0:
        raise SandboxIndisponivel("prazo do gateway excedido")
    Thread(target=consultar, daemon=True).start()
    try:
        bruto, erro = resultados.get(timeout=restante)
    except Empty as exc:
        raise SandboxIndisponivel("prazo do gateway excedido") from exc
    if erro:
        raise erro
    return bruto


def _snapshot(ctx, restricoes):
    dados = ctx.model_dump(mode="json", exclude={"estudante_id"})
    # O vault contém apenas dados sintéticos necessários ao planejamento.
    materiais = [{k: m[k] for k in ("id", "disciplina", "carga", "horas_estimadas", "dificuldade", "prazo")}
                 for m in dados.pop("materiais")]
    checkin = dados.pop("checkin")
    agenda = dados.pop("ocupados")
    regras = dict(teto_semanal_min=restricoes.teto_semanal_min, duracao_bloco_min=restricoes.duracao_bloco_min)
    return {"contexto.json": dados, "materiais.json": materiais, "agenda_ocupada.json": agenda,
            "checkin.json": checkin, "regras_semana.json": regras}


class SessaoWorkspace:
    def __init__(self, fluxo, pasta, preferido):
        self.f = fluxo
        self.b, self.r = fluxo.b, fluxo.r
        self.raiz = Path(pasta)
        self.preferido = preferido
        self.planejadores = {}
        self.validada = None
        self.versao = None
        self.historico = []
        self.vault = _snapshot(self.b.atual, self.b.restricoes)
        (self.raiz / "vault").mkdir(mode=0o700)
        (self.raiz / "scratch").mkdir(mode=0o700)
        for nome, dados in self.vault.items():
            caminho = self.raiz / "vault" / nome
            caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
            caminho.chmod(0o400)

    def _leitura(self, caminho):
        partes = PurePosixPath(caminho).parts
        if partes[:2] == ("/", "work"):
            partes = partes[2:]
        if len(partes) != 2 or partes[0] != "vault" or partes[1] not in self.vault:
            raise FerramentaRejeitada("caminho_rejeitado")
        # openat com O_NOFOLLOW rejeita substituições por symlink no arquivo e no diretório.
        dirfd = os.open(self.raiz / "vault", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(partes[1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dirfd)
            with os.fdopen(fd, encoding="utf-8") as arquivo:
                return json.loads(arquivo.read(MAX))
        finally:
            os.close(dirfd)

    def _nota(self, nome, conteudo):
        if PurePosixPath(nome).name != nome or nome in {".", "..", "journal.jsonl"}:
            raise FerramentaRejeitada("caminho_rejeitado")
        dirfd = os.open(self.raiz / "scratch", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(nome, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dirfd)
            with os.fdopen(fd, "w", encoding="utf-8") as arquivo:
                arquivo.write(conteudo)
        finally:
            os.close(dirfd)

    def _estado(self):
        dados = _snapshot(self.b.atual, self.b.restricoes)
        versao = sha256(json.dumps(dados, sort_keys=True).encode()).hexdigest()
        return dados, versao

    def estado_gateway(self):
        if self.versao is None:
            return "snapshot ainda não consultado; nenhuma grade"
        if self.f.snapshot is not self.b.atual or self._estado()[1] != self.versao:
            return "snapshot mudou e precisa de nova consulta"
        modo = "reducao_danos" if self.r.diretiva.rota == "reducao_danos" else "normal"
        if self.r.proposta is None:
            return (f"snapshot já consultado e atual; ainda não há grade. "
                    f"Pode chamar o planejador com modo {modo} e ferramenta {self.preferido}")
        if self.r.validacao is None:
            return "snapshot atual; grade pronta para validar"
        if self.r.aprovado:
            return "snapshot atual; grade aprovada e pronta para finalizar"
        return "snapshot atual; grade reprovada, leia as violações e escolha o próximo passo"

    def consultar(self):
        dados, versao = self._estado()
        atualizado = self.f.atualizar()
        mudou = atualizado or (self.versao is not None and self.versao != versao)
        self.versao = versao
        if self.r.contexto is None:
            try:
                self.f.research()
            except FalhaInjetada:
                self.f.carregar_cache()
        if mudou:
            self.r.proposta = self.r.validacao = self.validada = None
        if mudou or self.r.diretiva is None:
            self.f.diretiva()
        return dict(mudou=mudou, versao=versao, dados=dados, max_reajustes=self.b.caso.max_reajustes,
                    modo_requerido=("reducao_danos" if self.r.diretiva.rota == "reducao_danos" else "normal"),
                    planejador_preferido=self.preferido)

    def exigir_snapshot(self):
        if self.r.contexto is None:
            raise FerramentaRejeitada("consultar_snapshot_primeiro")
        if self.f.snapshot is not self.b.atual or self._estado()[1] != self.versao:
            raise FerramentaRejeitada("snapshot_desatualizado")

    def _grade(self):
        return dict(blocos=[b.model_dump(mode="json", include={
            "dia", "inicio", "fim", "material_id", "foco_min", "pausa_min",
        }) for b in self.r.proposta.blocos], modo=self.r.proposta.modo)

    def executar(self, a):
        r, b, f = self.r, self.b, self.f
        if isinstance(a, Listar):
            return {"arquivos": [f"vault/{nome}" for nome in self.vault]}
        if isinstance(a, Ler):
            return {"conteudo": self._leitura(a.caminho)}
        if isinstance(a, Escrever):
            self._nota(a.nome, a.conteudo)
            return {"gravada": True}
        if isinstance(a, Snapshot):
            return self.consultar()
        if isinstance(a, Encerrar):
            r.validacao = None if r.aprovado else r.validacao
            r.mensagem = None
            return {"fim": True, "motivo": a.motivo}
        self.exigir_snapshot()
        if isinstance(a, Planejar):
            if a.modo == "normal" and (exige_descanso(b.atual) or b.caso.rota == "reducao_danos"):
                raise FerramentaRejeitada("modo_requerido_reducao_danos")
            f.diretiva()
            if a.modo == "reducao_danos" and r.diretiva.rota != "reducao_danos":
                f.reduzir()
            if a.ferramenta not in self.planejadores:
                if a.ferramenta == self.preferido:
                    self.planejadores[a.ferramenta] = b.analysis
                else:
                    self.planejadores[a.ferramenta] = criar_planejador(a.ferramenta)
            b.analysis = self.planejadores[a.ferramenta]
            self.validada = None
            f.propor()
            return self._grade()
        if isinstance(a, Propor):
            proposta = _montar(r.contexto, r.diretiva, b.restricoes, a.blocos)
            if not b.integridade(proposta, b.atual):
                raise FerramentaRejeitada("proposta_invalida")
            b.analysis = self.planejadores.setdefault("heuristica", criar_planejador("heuristica"))
            r.proposta, r.validacao, self.validada = b.publicar_proposta(proposta, r.contexto), None, None
            return self._grade()
        if isinstance(a, Finalizar):
            if not r.aprovado or self.validada != (r.proposta.model_dump_json(), self.versao):
                raise FerramentaRejeitada("validacao_obrigatoria")
            try:
                f.justificar()
            except FalhaInjetada:
                pass
            if not b.aceitavel(r.proposta):
                raise FerramentaRejeitada("proposta_nao_passa_auditoria_final")
            try:
                f.comunicar()
                if a.resumo_estudante and b.comunicador is None:
                    from app.modules.rag.verificador import verificar
                    texto, _ = verificar(a.resumo_estudante, [])
                    b.comunicacao.update(origem="resumo_workspace", bruto=a.resumo_estudante)
                    r.mensagem = r.mensagem.model_copy(update={"markdown": f"{texto}\n\n{r.mensagem.markdown}"})
            except FalhaInjetada:
                f.mensagem_padrao()
            if self._estado()[1] != self.versao or not b.aceitavel(r.proposta):
                r.mensagem = None
                raise FerramentaRejeitada("snapshot_desatualizado")
            return {"fim": True, "entregue": True}
        if r.proposta is None:
            raise FerramentaRejeitada("proposta_obrigatoria")
        if isinstance(a, Validar):
            self.validada = None
            r.validacao = None
            aprovado = f.validar()
            if aprovado:
                self.validada = (r.proposta.model_dump_json(), self.versao)
            return {"aprovado": aprovado, "pode_reduzir": f.pode_reduzir(),
                    "violacoes": [v.regra for v in r.validacao.violacoes]}
        if isinstance(a, Reajustar):
            if r.validacao is None or r.aprovado or r.iteracoes >= b.caso.max_reajustes:
                raise FerramentaRejeitada("reajuste_indisponivel")
            self.validada = None
            f.reajustar()
            return self._grade()
        raise AssertionError("Ferramenta sem implementação")


class MaestroSandbox(Experimento):
    def __init__(self, variante="offline", provedor=None, *, limite=LIMITE_PASSOS, prazo=None, pasta=None, preferido=None):
        self.variante, self.nome = variante, VARIANTES[variante]
        self.provedor, self.limite = provedor, limite
        self.prazo = prazo if prazo is not None else (PRAZO_LIVE if variante == "live" else PRAZO)
        self.pasta, self.preferido = pasta or AQUI / "saidas_locais", preferido

    def planejar(self, b, r, traco):
        f = Fluxo(b, r)
        liberado = f.guarda()
        traco.append(dict(passo=0, ferramenta="guardrails", evento="liberado" if liberado else "bloqueado"))
        if not liberado:
            return r
        self.pasta.mkdir(exist_ok=True, parents=True)
        sessao = None
        try:
            with tempfile.TemporaryDirectory(prefix="workspace-", dir=self.pasta) as pasta:
                sessao = SessaoWorkspace(f, pasta, self.preferido)
                self._executar(sessao, traco)
        except (OSError, SandboxIndisponivel) as exc:
            b.erro_execucao = str(exc)
            r.validacao = r.mensagem = None
        b.registros_workspace = [registro for p in sessao.planejadores.values()
                                for registro in getattr(p, "registros", [])] if sessao else []
        return r

    def _executar(self, sessao, traco):
        fim = monotonic() + self.prazo
        with subprocess.Popen(_comando(sessao.raiz, self.variante), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env={}, close_fds=True) as proc:
            sessao.b.worker_lancado = True
            canal = _Canal(proc, fim)
            try:
                journal = sessao.raiz / "scratch" / "journal.jsonl"
                with journal.open("x", encoding="utf-8") as arq:
                    self._turnos(sessao, traco, canal, arq)
            finally:
                proc.kill()
                canal.sel.close()

    def _turnos(self, sessao, traco, canal, journal):
        for passo in range(1, self.limite + 1):
            pedido = canal.receber()
            ferramenta, erro, bruto_modelo = None, None, None
            gateway = self.variante == "live" and pedido == b'{"gateway": "escolher"}'
            try:
                if gateway:
                    if self.provedor is None:
                        raise SandboxIndisponivel("gateway indisponível")
                    sessao.b.llm += 1
                    bruto_modelo = _pendente(self.provedor, sessao, canal.fim, self.limite)
                    escolha = EscolhaWorkspace.model_validate_json(bruto_modelo)
                    canal.enviar(escolha.model_dump(mode="json"))
                    pedido = canal.receber()
                    if json.loads(pedido) != escolha.acao.model_dump(mode="json"):
                        raise FerramentaRejeitada("resposta_gateway_alterada")
                acao = Acao.validate_json(pedido)
                ferramenta = acao.tool
                resultado = sessao.executar(acao)
            except LimiteChamadas as exc:
                raise SandboxIndisponivel("orçamento de chamadas do workspace esgotado") from exc
            except ValidationError:
                resultado, erro = {"erro": "esquema"}, "esquema"
            except FerramentaRejeitada as exc:
                erro = str(exc)
                resultado = {"erro": erro}
            except (ValueError, OSError, FalhaInjetada) as exc:
                erro = type(exc).__name__
                resultado = {"erro": erro}
            except Exception as exc:
                if isinstance(exc, SandboxIndisponivel):
                    raise
                erro = type(exc).__name__
                resultado = {"erro": erro}
            resultado_historico = resultado
            if ferramenta == "consultar_snapshot" and not resultado.get("mudou") and "versao" in resultado:
                if any(h["resultado"].get("versao") == resultado["versao"] and "dados" in h["resultado"]
                       for h in sessao.historico[-11:]):
                    resultado_historico = {k: v for k, v in resultado.items() if k != "dados"}
            sessao.historico.append(dict(ferramenta=ferramenta, resultado=resultado_historico))
            sessao.b.decisoes.append(dict(fase="workspace", bruta=bruto_modelo if gateway else pedido.decode(errors="replace"),
                                          aplicada=ferramenta if not erro else None, erro=erro))
            evento = dict(passo=passo, ferramenta=ferramenta, evento="rejeitada" if erro else "ok",
                          erro=erro, mudou=resultado.get("mudou"), entrega=resultado.get("entregue", False))
            traco.append(evento)
            journal.write(json.dumps(evento) + "\n")
            journal.flush()
            canal.enviar(resultado)
            if resultado.get("fim"):
                return
        raise SandboxIndisponivel("limite de passos do workspace")
