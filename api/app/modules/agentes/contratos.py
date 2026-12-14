"""Contratos JSON entre o Maestro e as skills ([0.1]).

A comunicação interna é só JSON validado: cada agente recebe e devolve um destes modelos, nunca texto livre
no controle. Cada contrato tem um dono, e só o dono muda o contrato, por PR, com o aval de quem consome:

| Modelo                              | Dono (produz)            | Quem consome                         |
| :---------------------------------- | :----------------------- | :----------------------------------- |
| Veredito                            | Validation (guardrails)  | Maestro                              |
| DiretivaMaestro                     | Maestro                  | todos                                |
| ContextoEstudante                   | Research                 | Analysis, Validation, Communication  |
| PropostaGrade, BlocoEstudo          | Analysis                 | Validation, Communication            |
| ResultadoValidacao, Violacao        | Validation               | Maestro, Analysis                    |
| MensagemFinal                       | Communication            | Maestro, web                         |
| ProvedorAgenda (interface)          | Research                 | Maestro                              |
| ResultadoExtracao, DocumentoEnviado | Multimodal               | Research, web, Maestro               |
| ExtratorDocumentos (interface)      | Multimodal               | Research, web                        |

Convenções:
- Datas são `date` (ISO "2026-11-30") e horários são `time` ("08:30"). Uma janela não cruza a meia-noite:
  o sono das 23h às 7h vira duas janelas (23:00-23:59 de um dia e 00:00-07:00 do seguinte).
- `extra="forbid"`: campo a mais é erro. Assim uma saída do LLM com chave inventada não passa calada.
- `esquema(Modelo)` gera o JSON Schema para usar como `format` no Ollama.
"""

import hashlib
import json
from datetime import date, time
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

CargaCognitiva = Literal["alta", "baixa"]
AlinhamentoBloco = Literal["preferido", "aceitavel", "fallback_vale"]
Cronotipo = Literal["matutino", "vespertino", "noturno"]
Regra = Literal["CONFLITO_AGENDA", "INTEGRIDADE_CIRCADIANA", "SOBRECARGA"]
TipoDocumento = Literal["pdf", "imagem", "audio", "docx", "pptx", "texto"]
TipoJanelaExtraida = Literal["ocupado", "prazo"]
CampoMaterial = Literal["id", "disciplina", "titulo", "carga", "horas_estimadas", "dificuldade", "prazo"]
CampoCheckIn = Literal["energia", "horas_sono", "estresse"]


class Contrato(BaseModel):
    model_config = ConfigDict(extra="forbid")


def esquema(modelo: type[BaseModel]) -> dict:
    """JSON Schema do contrato, para a saída estruturada do Ollama (`format=`)."""
    return modelo.model_json_schema()


# ---------------------------------------------------------------- tipos base
class Janela(Contrato):
    """Intervalo de um dia, [inicio, fim). Usado para livres, ocupados, picos, vales, sono e refeições."""

    dia: date
    inicio: time
    fim: time

    @model_validator(mode="after")
    def _ordem(self):
        if self.inicio >= self.fim:
            raise ValueError(f"janela de {self.dia}: inicio ({self.inicio}) precisa ser antes do fim ({self.fim})")
        return self


class CheckIn(Contrato):
    """Como o estudante acordou. 1 = muito baixo, 5 = muito alto."""

    energia: int = Field(ge=1, le=5)
    horas_sono: float = Field(ge=0, le=24)
    estresse: int = Field(ge=1, le=5)


class Material(Contrato):
    id: str
    disciplina: str
    titulo: str
    carga: CargaCognitiva  # alta: exatas, programação, resolução de problemas; baixa: leitura leve, flashcards
    horas_estimadas: float = Field(gt=0)
    dificuldade: int = Field(ge=1, le=5)
    prazo: date | None = None


# ---------------------------------------------------------------- Research -> Analysis, Validation, Communication
class ContextoEstudante(Contrato):
    estudante_id: str
    cronotipo: Cronotipo
    semana_inicio: date
    livres: list[Janela]
    ocupados: list[Janela] = []
    picos: list[Janela] = []      # janelas de pico circadiano (alta carga)
    vales: list[Janela] = []      # janelas de vale, ex.: pós-prandial (baixa carga)
    sono: list[Janela] = []
    refeicoes: list[Janela] = []
    materiais: list[Material]
    checkin: CheckIn
    checkin_registrado: bool = True
    indice_capacidade: float = Field(ge=0, le=1)  # Mantido para consumidores legados.
    humor: int | None = Field(default=None, ge=1, le=5)
    fadiga: int | None = Field(default=None, ge=1, le=5)


# ---------------------------------------------------------------- Analysis -> Validation, Communication
def gerar_bloco_ocorrencia_id(
    estudante_id: str, dia: date, inicio: time, fim: time, material_id: str,
) -> str:
    partes = (estudante_id, dia, inicio, fim, material_id)
    serializado = json.dumps(partes, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"bloco_{hashlib.sha256(serializado.encode()).hexdigest()[:32]}"


class AvisoValidacao(Contrato):
    codigo: str
    mensagem: str
    severidade: Literal["info", "aviso"] = "aviso"
    dia: date | None = None
    disciplina: str | None = None
    blocos_ids: list[str] = Field(default_factory=list)


class BlocoEstudo(Contrato):
    """Um bloco de foco. [inicio, fim) é o tempo de foco; a pausa vem logo depois."""

    id: str
    dia: date
    inicio: time
    fim: time
    disciplina: str
    material_id: str
    carga: CargaCognitiva
    tecnica: str
    foco_min: int = Field(gt=0)
    pausa_min: int = Field(ge=0)
    justificativa: str = ""
    fontes: list[str] = []  # ex.: ["artigo_400535161ee2"] (id da camada ouro)

    bloco_ocorrencia_id: str | None = None
    alinhamento: AlinhamentoBloco | None = None
    motivo_escolha: str | None = None
    preset_id: str | None = None
    card_id: str | None = None

    @model_validator(mode="after")
    def _ordem(self):
        if self.inicio >= self.fim:
            raise ValueError(f"bloco {self.id}: inicio ({self.inicio}) precisa ser antes do fim ({self.fim})")
        return self


class PropostaGrade(Contrato):
    estudante_id: str
    semana_inicio: date
    modo: Literal["normal", "reducao_danos"] = "normal"
    blocos: list[BlocoEstudo]
    fora_da_grade: list[str] = []  # ids dos materiais que não couberam (nada é inventado fora das janelas)
    iteracao: int = Field(default=0, ge=0)  # quantos reajustes já houve
    deficit_min: int = Field(default=0, ge=0)
    avisos: list[AvisoValidacao] = Field(default_factory=list)


# ---------------------------------------------------------------- Validation -> Maestro, Analysis
class Violacao(Contrato):
    regra: Regra
    dia: date
    bloco_id: str | None = None   # None quando a violação é do dia inteiro (ex.: SOBRECARGA)
    mensagem: str
    excesso_min: int | None = Field(default=None, ge=0)  # quanto cortar ou mover, quando se aplica


class ResultadoValidacao(Contrato):
    status: Literal["APROVADO", "REPROVADO"]
    violacoes: list[Violacao] = []
    avisos: list[AvisoValidacao] = Field(default_factory=list)

    @model_validator(mode="after")
    def _coerente(self):
        if (self.status == "REPROVADO") != bool(self.violacoes):
            raise ValueError("REPROVADO exige ao menos uma violação; APROVADO não pode ter violações")
        return self


# ---------------------------------------------------------------- esqueletos (o dono de cada um detalha no PR)
class Veredito(Contrato):
    """Guardrails -> Maestro."""

    permitido: bool
    categoria: Literal["OK", "PROMPT_INJECTION", "HATE_SPEECH", "MEDICAL_ADVICE", "OUT_OF_SCOPE"] = "OK"
    resposta_bloqueio: str | None = None


class DiretivaMaestro(Contrato):
    """Maestro -> todos."""

    intencao: str
    rota: Literal["planejar", "reajustar", "reducao_danos", "explicar", "recusar"]
    iteracao: int = Field(default=0, ge=0)


class MensagemFinal(Contrato):
    """Communication -> Maestro, web."""

    markdown: str
    tom: str
    links: list[str] = []


class ProvedorAgenda(Protocol):
    """Research -> Maestro: Google Calendar somente leitura (ADR-0007) ou AgendaLocal sem agenda conectada."""

    def ler_janelas(self, inicio: date, fim: date) -> tuple[list[Janela], list[Janela]]:
        """Devolve (livres, ocupados) entre as duas datas. Somente leitura (nenhuma escrita externa)."""
        ...


# ---------------------------------------------------------------- Multimodal -> Research, web, Maestro ([6.1])
class DocumentoEnviado(Contrato):
    """Metadados do arquivo enviado pelo estudante para extração multimodal."""

    id: str = Field(min_length=1)
    estudante_id: str = Field(min_length=1)
    tipo: TipoDocumento
    nome_arquivo: str = Field(min_length=1)
    paginas: int | None = Field(default=None, ge=1)
    hash: str = Field(min_length=8)  # SHA-256 (ou hash hexadecimal) do conteúdo enviado

    @model_validator(mode="after")
    def _coerencia_tipo_paginas(self):
        if self.tipo in ("pdf", "pptx") and self.paginas is None:
            raise ValueError(f"DocumentoEnviado do tipo '{self.tipo}' exige o número de páginas/slides (>= 1)")
        if self.tipo == "audio" and self.paginas is not None:
            raise ValueError("DocumentoEnviado do tipo 'audio' não deve informar páginas")
        return self


class Evidencia(Contrato):
    """Localização (página do PDF ou região da imagem/áudio) e trecho literal de onde o campo saiu."""

    pagina: int | None = Field(default=None, ge=1)
    regiao: str | None = Field(default=None, min_length=1)
    trecho: str = Field(min_length=1)

    @model_validator(mode="after")
    def _localizacao(self):
        if self.pagina is None and self.regiao is None:
            raise ValueError("Evidencia precisa informar 'pagina' (PDF) ou 'regiao' (imagem/áudio)")
        return self


class MaterialExtraido(Contrato):
    """Candidato a `Material` extraído de um documento, com evidência por campo e nível de confiança."""

    id: str = Field(min_length=1)
    disciplina: str = Field(min_length=1)
    titulo: str = Field(min_length=1)
    carga: CargaCognitiva
    horas_estimadas: float = Field(gt=0)
    dificuldade: int = Field(ge=1, le=5)
    prazo: date | None = None
    evidencias: dict[CampoMaterial, Evidencia] = Field(min_length=1)
    confianca: float = Field(ge=0, le=1)
    requer_confirmacao: bool = True

    def para_material(self, confirmado: bool = False) -> Material:
        """Converte em `Material` válido sem perder nenhum campo.

        Quando `requer_confirmacao=True`, exige `confirmado=True` (ou chamada via `.confirmar()`).
        """
        if self.requer_confirmacao and not confirmado:
            raise ValueError(f"MaterialExtraido '{self.id}' requer confirmação antes de virar Material")
        return Material(
            id=self.id,
            disciplina=self.disciplina,
            titulo=self.titulo,
            carga=self.carga,
            horas_estimadas=self.horas_estimadas,
            dificuldade=self.dificuldade,
            prazo=self.prazo,
        )

    def confirmar(self) -> Material:
        """Atalho explícito: marca como confirmado pelo estudante e devolve um `Material` válido."""
        return self.para_material(confirmado=True)


class JanelaExtraida(Contrato):
    """Uma `Janela` (horário ocupado ou janela de prazo/avaliação) extraída com evidência e confiança."""

    janela: Janela
    tipo: TipoJanelaExtraida
    descricao: str = ""
    evidencia: Evidencia
    confianca: float = Field(ge=0, le=1)


class ResultadoExtracao(Contrato):
    """Saída estruturada do extrator multimodal ([6.1]) consumida pela web e pelo Research."""

    documento: DocumentoEnviado
    materiais: list[MaterialExtraido] = []
    janelas: list[JanelaExtraida] = []
    avisos: list[str] = []

    @model_validator(mode="after")
    def _paginas_dentro_do_documento(self):
        total = self.documento.paginas
        if total is None:
            return self
        for mat in self.materiais:
            for campo, ev in mat.evidencias.items():
                if ev.pagina is not None and ev.pagina > total:
                    raise ValueError(
                        f"Evidencia do material '{mat.id}' (campo '{campo}') cita página {ev.pagina}, "
                        f"mas o documento tem {total} página(s)"
                    )
        for j in self.janelas:
            if j.evidencia.pagina is not None and j.evidencia.pagina > total:
                raise ValueError(
                    f"Evidencia da janela de {j.janela.dia} cita página {j.evidencia.pagina}, "
                    f"mas o documento tem {total} página(s)"
                )
        return self


class CheckInExtraido(Contrato):
    """Saída estruturada do check-in falado por áudio ([6.9]).

    Campos não ditos permanecem `None` e são listados em `campos_faltantes`
    para o estudante completar antes de virar um `CheckIn` oficial.
    """

    documento: DocumentoEnviado
    transcricao: str = Field(min_length=1)
    energia: int | None = Field(default=None, ge=1, le=5)
    horas_sono: float | None = Field(default=None, ge=0, le=24)
    estresse: int | None = Field(default=None, ge=1, le=5)
    observacoes: str | None = None
    campos_faltantes: list[CampoCheckIn] = []
    evidencias: dict[CampoCheckIn, Evidencia] = {}
    requer_confirmacao: bool = True
    avisos: list[str] = []

    @model_validator(mode="after")
    def _coerencia_campos_checkin(self):
        if self.documento.tipo != "audio":
            raise ValueError("CheckInExtraido exige DocumentoEnviado com tipo='audio'")
        ausentes: list[CampoCheckIn] = []
        for campo in ("energia", "horas_sono", "estresse"):
            valor = getattr(self, campo)
            if valor is None:
                ausentes.append(campo)
            elif campo not in self.evidencias:
                raise ValueError(f"Campo preenchido '{campo}' em CheckInExtraido exige evidência literal")
        if sorted(self.campos_faltantes) != sorted(ausentes):
            raise ValueError(
                f"campos_faltantes ({self.campos_faltantes}) deve corresponder aos campos ausentes ({ausentes})"
            )
        return self

    def para_checkin(
        self,
        *,
        energia: int | None = None,
        horas_sono: float | None = None,
        estresse: int | None = None,
        confirmado: bool = False,
    ) -> CheckIn:
        """Converte em `CheckIn` oficial, exigindo confirmação e preenchimento dos campos em branco."""
        if self.requer_confirmacao and not confirmado:
            raise ValueError("CheckInExtraido requer confirmação antes de virar CheckIn")
        e_final = energia if energia is not None else self.energia
        h_final = horas_sono if horas_sono is not None else self.horas_sono
        s_final = estresse if estresse is not None else self.estresse
        faltando = [
            nome
            for nome, val in (("energia", e_final), ("horas_sono", h_final), ("estresse", s_final))
            if val is None
        ]
        if faltando:
            raise ValueError(f"Complete os campos não ditos no áudio antes de confirmar: {', '.join(faltando)}")
        return CheckIn(energia=e_final, horas_sono=h_final, estresse=s_final)

    def confirmar(
        self,
        *,
        energia: int | None = None,
        horas_sono: float | None = None,
        estresse: int | None = None,
    ) -> CheckIn:
        """Confirma o check-in falado, aceitando complementação dos campos em branco."""
        return self.para_checkin(energia=energia, horas_sono=horas_sono, estresse=estresse, confirmado=True)


class ExtratorDocumentos(Protocol):
    """Multimodal -> Research, web: extrator real (Ollama/PDF) ou o ExtratorFake de tests/fakes_multimodal.py."""

    def extrair(self, documento: DocumentoEnviado) -> ResultadoExtracao:
        """Extrai materiais, janelas e avisos a partir de um documento enviado."""
        ...
