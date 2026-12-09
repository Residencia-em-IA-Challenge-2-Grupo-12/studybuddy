"""Integração com Google Calendar somente leitura ([2.4] Issue #15 / ADR-0007).

Implementa o protocolo `ProvedorAgenda` definido em `api/app/modules/agentes/contratos.py`:
  - `ler_janelas(inicio: date, fim: date) -> tuple[list[Janela], list[Janela]]`

Por decisão arquitetural (ADR-0007 / RNF09), esta integração é estritamente somente leitura:
  - OAuth usa exclusivamente o escopo `https://www.googleapis.com/auth/calendar.readonly`.
  - Nenhuma operação de escrita (POST/PUT/PATCH/DELETE) é permitida na API do Google Calendar.
  - Tokens de acesso ficam restritos a `.env` ou banco local, nunca em logs, exceções ou prompts.

Oferece duas implementações intercambiáveis:
  1. `GoogleCalendarProvedor`: cliente HTTP REST somente leitura (GET) para a API v3 do Google Calendar
     (`https://www.googleapis.com/calendar/v3/calendars/{calendar_id}/events`).
  2. `AgendaFake`: implementação determinística em memória para testes unitários, CI e modo offline.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from app.modules.agentes.analysis.janelas import hora, minutos, por_dia, subtrair, unir
from app.modules.agentes.contratos import Contrato, Janela, ProvedorAgenda

logger = logging.getLogger("studybuddy.research.agenda")

FIM_DIA_MIN = 23 * 60 + 59
MAX_PAGINAS_EVENTOS = 100
GOOGLE_CALENDAR_SCOPE_READONLY = "https://www.googleapis.com/auth/calendar.readonly"
GOOGLE_OAUTH_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
_METODOS_PERMITIDOS_AGENDA = frozenset({"GET"})


class ErroAgenda(RuntimeError):
    """Falha na leitura ou configuração da integração somente leitura do Google Calendar."""

    def __init__(self, mensagem: str, *, status: int | None = None) -> None:
        super().__init__(mensagem)
        self.status = status


class DataHoraCalendar(Contrato):
    """Estrutura `start` / `end` da API v3 do Google Calendar."""

    dateTime: str | None = None
    date: str | None = None
    timeZone: str | None = None


class EventoGoogleCalendar(Contrato):
    """Representação validada de um evento retornado pela API do Google Calendar."""

    id: str = ""
    summary: str = ""
    description: str = ""
    status: str = "confirmed"
    start: DataHoraCalendar
    end: DataHoraCalendar


def validar_escopo_somente_leitura(escopo: str) -> str:
    """Garante que o escopo OAuth seja estritamente `calendar.readonly` (ADR-0007 / RNF09)."""
    normalizado = escopo.strip()
    partes = [p for p in normalizado.split() if p]
    if partes != [GOOGLE_CALENDAR_SCOPE_READONLY]:
        raise ValueError(
            f"Escopo inválido ({escopo!r}): apenas {GOOGLE_CALENDAR_SCOPE_READONLY!r} é permitido (ADR-0007)."
        )
    return GOOGLE_CALENDAR_SCOPE_READONLY


def montar_url_oauth_google(
    client_id: str,
    redirect_uri: str,
    *,
    state: str = "",
    login_hint: str | None = None,
) -> str:
    """Monta a URL de consentimento OAuth 2.0 do Google restrita ao escopo `calendar.readonly`."""
    if not client_id.strip():
        raise ValueError("GOOGLE_CALENDAR_CLIENT_ID não configurado.")
    if not redirect_uri.strip():
        raise ValueError("GOOGLE_CALENDAR_REDIRECT_URI não configurado.")

    params: dict[str, str] = {
        "client_id": client_id.strip(),
        "redirect_uri": redirect_uri.strip(),
        "response_type": "code",
        "scope": GOOGLE_CALENDAR_SCOPE_READONLY,
        "access_type": "offline",
        "include_granted_scopes": "false",
        "prompt": "consent",
    }
    if state.strip():
        params["state"] = state.strip()
    if login_hint and login_hint.strip():
        params["login_hint"] = login_hint.strip()
    return f"{GOOGLE_OAUTH_AUTH_URL}?{urllib.parse.urlencode(params)}"


def _trocar_token_padrao(url: str, form: dict[str, str]) -> dict[str, Any]:
    """POST x-www-form-urlencoded exclusivo para o endpoint de token OAuth 2.0 do Google."""
    dados = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=dados,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            conteudo = resp.read().decode("utf-8")
            return json.loads(conteudo) if conteudo else {}
    except urllib.error.HTTPError as exc:
        raise ErroAgenda(
            f"Google OAuth recusou a troca do código de autorização (HTTP {exc.code}).",
            status=exc.code,
        ) from exc
    except urllib.error.URLError as exc:
        raise ErroAgenda(f"Não foi possível alcançar o endpoint OAuth do Google: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise ErroAgenda("Resposta inválida (não JSON) do endpoint OAuth do Google.") from exc


def trocar_codigo_oauth_google(
    *,
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    token_client: Callable[[str, dict[str, str]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Troca o `code` OAuth 2.0 por token de acesso validando escopo estritamente `calendar.readonly`."""
    if not code.strip():
        raise ValueError("Código de autorização OAuth ausente.")
    if not client_id.strip() or not client_secret.strip():
        raise ValueError("Credenciais OAuth do Google Calendar não configuradas no ambiente.")
    if not redirect_uri.strip():
        raise ValueError("GOOGLE_CALENDAR_REDIRECT_URI não configurado.")

    cliente = token_client or _trocar_token_padrao
    resposta = cliente(
        GOOGLE_OAUTH_TOKEN_URL,
        {
            "code": code.strip(),
            "client_id": client_id.strip(),
            "client_secret": client_secret.strip(),
            "redirect_uri": redirect_uri.strip(),
            "grant_type": "authorization_code",
        },
    )

    access_token = str(resposta.get("access_token") or "").strip()
    if not access_token:
        raise ErroAgenda("Google OAuth não devolveu access_token válido.")

    escopo_raw = str(resposta.get("scope") or GOOGLE_CALENDAR_SCOPE_READONLY)
    escopo_validado = validar_escopo_somente_leitura(escopo_raw)

    expira_em: str | None = None
    expires_in = resposta.get("expires_in")
    if isinstance(expires_in, (int, float)) and expires_in > 0:
        expira_em = (datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))).isoformat()

    refresh_token_raw = resposta.get("refresh_token")
    refresh_token = str(refresh_token_raw).strip() if refresh_token_raw else None
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "escopo": escopo_validado,
        "expira_em": expira_em,
    }


def renovar_token_google(
    *,
    refresh_token: str,
    client_id: str,
    client_secret: str,
    token_client: Callable[[str, dict[str, str]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Troca o `refresh_token` por um access token novo (o do Google vale cerca de 1 hora).

    Mantém a exigência de escopo somente leitura. O Google normalmente não devolve outro `refresh_token`
    nesta troca; quando não devolve, o atual continua valendo.
    """
    if not refresh_token.strip():
        raise ValueError("Credencial da agenda sem refresh_token para renovar o acesso.")
    if not client_id.strip() or not client_secret.strip():
        raise ValueError("Credenciais OAuth do Google Calendar não configuradas no ambiente.")
    cliente = token_client or _trocar_token_padrao
    resposta = cliente(
        GOOGLE_OAUTH_TOKEN_URL,
        {
            "refresh_token": refresh_token.strip(),
            "client_id": client_id.strip(),
            "client_secret": client_secret.strip(),
            "grant_type": "refresh_token",
        },
    )
    access_token = str(resposta.get("access_token") or "").strip()
    if not access_token:
        raise ErroAgenda("Google OAuth não devolveu access_token ao renovar a credencial.")
    escopo = validar_escopo_somente_leitura(str(resposta.get("scope") or GOOGLE_CALENDAR_SCOPE_READONLY))
    expira_em: str | None = None
    expires_in = resposta.get("expires_in")
    if isinstance(expires_in, (int, float)) and expires_in > 0:
        expira_em = (datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))).isoformat()
    novo_refresh = str(resposta.get("refresh_token") or "").strip() or refresh_token.strip()
    return {"access_token": access_token, "refresh_token": novo_refresh, "escopo": escopo, "expira_em": expira_em}


def _iterar_dias(inicio: date, fim: date) -> list[date]:
    if fim < inicio:
        return []
    total = (fim - inicio).days + 1
    return [inicio + timedelta(days=i) for i in range(total)]


def quebrar_evento_em_janelas(
    dt_inicio: datetime,
    dt_fim: datetime,
    *,
    dia_min: date | None = None,
    dia_max: date | None = None,
) -> list[Janela]:
    """Converte um intervalo `[dt_inicio, dt_fim)` em uma ou mais `Janela`, sem cruzar a meia-noite."""
    if dt_fim <= dt_inicio:
        return []

    janelas: list[Janela] = []
    cursor = dt_inicio
    while cursor.date() < dt_fim.date():
        dia_atual = cursor.date()
        ini_t = time(cursor.hour, cursor.minute)
        if ini_t < time(23, 59):
            if (dia_min is None or dia_atual >= dia_min) and (dia_max is None or dia_atual <= dia_max):
                janelas.append(Janela(dia=dia_atual, inicio=ini_t, fim=time(23, 59)))
        cursor = datetime.combine(dia_atual + timedelta(days=1), time(0, 0), tzinfo=dt_inicio.tzinfo)

    dia_final = dt_fim.date()
    ini_final = time(cursor.hour, cursor.minute)
    fim_final = time(dt_fim.hour, dt_fim.minute)
    if ini_final < fim_final:
        if (dia_min is None or dia_final >= dia_min) and (dia_max is None or dia_final <= dia_max):
            janelas.append(Janela(dia=dia_final, inicio=ini_final, fim=fim_final))

    return janelas


def parse_evento_google(
    item: dict[str, Any],
    *,
    dia_min: date | None = None,
    dia_max: date | None = None,
) -> list[Janela]:
    """Valida um item bruto do Google Calendar e o transforma em objetos `Janela` (`ocupados`)."""
    ignorar_chaves = {
        k: v
        for k, v in item.items()
        if k in {"id", "summary", "description", "status", "start", "end"}
    }
    for campo in ("start", "end"):
        if isinstance(ignorar_chaves.get(campo), dict):
            ignorar_chaves[campo] = {
                k: v for k, v in ignorar_chaves[campo].items() if k in {"dateTime", "date", "timeZone"}
            }

    ev = EventoGoogleCalendar.model_validate(ignorar_chaves)
    if ev.status == "cancelled":
        return []

    if ev.start.dateTime and ev.end.dateTime:
        dt_ini = datetime.fromisoformat(ev.start.dateTime.replace("Z", "+00:00"))
        dt_fim = datetime.fromisoformat(ev.end.dateTime.replace("Z", "+00:00"))
        return quebrar_evento_em_janelas(dt_ini, dt_fim, dia_min=dia_min, dia_max=dia_max)

    if ev.start.date and ev.end.date:
        d_ini = date.fromisoformat(ev.start.date)
        d_fim = date.fromisoformat(ev.end.date)
        janelas: list[Janela] = []
        cursor = d_ini
        while cursor < d_fim:
            if (dia_min is None or cursor >= dia_min) and (dia_max is None or cursor <= dia_max):
                janelas.append(Janela(dia=cursor, inicio=time(0, 0), fim=time(23, 59)))
            cursor += timedelta(days=1)
        return janelas

    return []


def derivar_janelas_livres(
    dias: Iterable[date],
    *,
    ocupados: Iterable[Janela] = (),
    sono: Iterable[Janela] = (),
    refeicoes: Iterable[Janela] = (),
    expediente_estudo: tuple[time, time] = (time(7, 0), time(18, 0)),
) -> list[Janela]:
    """Deriva as janelas `livres` do dia recortando o horário ativo contra sono, refeições e ocupados."""
    ini_base = minutos(expediente_estudo[0])
    fim_base = minutos(expediente_estudo[1])
    if ini_base >= fim_base:
        ini_base, fim_base = 7 * 60, 18 * 60

    cortes_por_dia = por_dia([*sono, *refeicoes])
    ocupados_por_dia = por_dia(ocupados)

    livres: list[Janela] = []
    for dia in dias:
        base_dia = [(ini_base, fim_base)]
        cortes = unir([*cortes_por_dia.get(dia, []), *ocupados_por_dia.get(dia, [])])
        for a, b in subtrair(base_dia, cortes):
            if a < b:
                livres.append(Janela(dia=dia, inicio=hora(a), fim=hora(b)))
    return livres


class AgendaFake(ProvedorAgenda):
    """Implementação determinística somente leitura de `ProvedorAgenda` para testes e modo offline."""

    def __init__(
        self,
        *,
        livres: list[Janela] | None = None,
        ocupados: list[Janela] | None = None,
        eventos_google: list[dict[str, Any]] | None = None,
        sono: list[Janela] | None = None,
        refeicoes: list[Janela] | None = None,
        expediente_estudo: tuple[time, time] = (time(7, 0), time(18, 0)),
    ) -> None:
        self._livres_fixos = list(livres) if livres is not None else None
        self._ocupados = list(ocupados or [])
        self._eventos_google = list(eventos_google or [])
        self._sono = list(sono or [])
        self._refeicoes = list(refeicoes or [])
        self._expediente = expediente_estudo

    def ler_janelas(self, inicio: date, fim: date) -> tuple[list[Janela], list[Janela]]:
        ocupados_periodo = [j for j in self._ocupados if inicio <= j.dia <= fim]
        for evento in self._eventos_google:
            ocupados_periodo.extend(parse_evento_google(evento, dia_min=inicio, dia_max=fim))
        ocupados_periodo.sort(key=lambda j: (j.dia, j.inicio, j.fim))

        if self._livres_fixos is not None:
            livres_periodo = [j for j in self._livres_fixos if inicio <= j.dia <= fim]
            return livres_periodo, ocupados_periodo

        dias = _iterar_dias(inicio, fim)
        livres_derivados = derivar_janelas_livres(
            dias,
            ocupados=ocupados_periodo,
            sono=self._sono,
            refeicoes=self._refeicoes,
            expediente_estudo=self._expediente,
        )
        return livres_derivados, ocupados_periodo


class GoogleCalendarProvedor(ProvedorAgenda):
    """Cliente somente leitura (GET / `calendar.readonly`) da API v3 do Google Calendar (ADR-0007)."""

    BASE_URL = "https://www.googleapis.com/calendar/v3"
    ESCOPO = GOOGLE_CALENDAR_SCOPE_READONLY
    SCOPES = (GOOGLE_CALENDAR_SCOPE_READONLY,)

    def __init__(
        self,
        *,
        calendar_id: str = "primary",
        access_token: str | None = None,
        fuso_horario: str = "America/Sao_Paulo",
        offset_iso: str = "-03:00",
        expediente_estudo: tuple[time, time] = (time(7, 0), time(18, 0)),
        sono: list[Janela] | None = None,
        refeicoes: list[Janela] | None = None,
        http_client: Callable[[str, str, dict[str, Any] | None, dict[str, str]], dict[str, Any]] | None = None,
    ) -> None:
        self.calendar_id = calendar_id
        self._access_token = (access_token or "").strip()
        self.fuso_horario = fuso_horario
        self.offset_iso = offset_iso
        self.expediente_estudo = expediente_estudo
        self._sono = list(sono or [])
        self._refeicoes = list(refeicoes or [])
        self._http_client = http_client or self._requisicao_padrao

    @property
    def autenticado(self) -> bool:
        return bool(self._access_token)

    def __repr__(self) -> str:
        return (
            f"GoogleCalendarProvedor(calendar_id={self.calendar_id!r}, "
            f"autenticado={self.autenticado}, escopo={self.ESCOPO!r})"
        )

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        return headers

    @staticmethod
    def _garantir_somente_leitura(metodo: str) -> str:
        metodo_norm = metodo.strip().upper()
        if metodo_norm not in _METODOS_PERMITIDOS_AGENDA:
            raise ErroAgenda(
                f"Operação de escrita ({metodo_norm}) bloqueada: "
                "a integração com o Google Calendar é somente leitura (ADR-0007)."
            )
        return metodo_norm

    @staticmethod
    def _requisicao_padrao(
        metodo: str,
        url: str,
        corpo: dict[str, Any] | None,
        headers: dict[str, str],
    ) -> dict[str, Any]:
        metodo_norm = GoogleCalendarProvedor._garantir_somente_leitura(metodo)
        if corpo is not None:
            raise ErroAgenda("Corpo de requisição não é permitido em integração somente leitura (ADR-0007).")
        req = urllib.request.Request(url, data=None, headers=headers, method=metodo_norm)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                conteudo = resp.read().decode("utf-8")
                return json.loads(conteudo) if conteudo else {}
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                msg = "Google Calendar recusou a credencial (401): token ausente, inválido ou expirado."
            elif exc.code == 403:
                msg = "Google Calendar negou o acesso (403): permissão calendar.readonly ou cota insuficiente."
            else:
                msg = f"Google Calendar respondeu HTTP {exc.code} em {metodo_norm}."
            raise ErroAgenda(msg, status=exc.code) from exc
        except urllib.error.URLError as exc:
            raise ErroAgenda(f"Não foi possível alcançar o Google Calendar: {exc.reason}") from exc
        except json.JSONDecodeError as exc:
            raise ErroAgenda("Resposta inválida (não JSON) do Google Calendar.") from exc

    def _executar_leitura(self, url: str) -> dict[str, Any]:
        metodo_norm = self._garantir_somente_leitura("GET")
        return self._http_client(metodo_norm, url, None, self._headers())

    def ler_janelas(self, inicio: date, fim: date) -> tuple[list[Janela], list[Janela]]:
        """Consulta eventos no Google Calendar (somente GET) entre `inicio` e `fim` e devolve `(livres, ocupados)`."""
        time_min = f"{inicio.isoformat()}T00:00:00{self.offset_iso}"
        time_max = f"{fim.isoformat()}T23:59:59{self.offset_iso}"
        cal_encoded = urllib.parse.quote(self.calendar_id, safe="")
        base = {
            "timeMin": time_min,
            "timeMax": time_max,
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": "250",
        }

        itens: list[dict[str, Any]] = []
        page_token: str | None = None
        vistos: set[str] = set()
        for _ in range(MAX_PAGINAS_EVENTOS):
            params = dict(base)
            if page_token:
                params["pageToken"] = page_token
            url = f"{self.BASE_URL}/calendars/{cal_encoded}/events?{urllib.parse.urlencode(params)}"
            resposta = self._executar_leitura(url)
            itens.extend(resposta.get("items", []))
            page_token = resposta.get("nextPageToken")
            if not page_token:
                break
            if page_token in vistos:
                raise ErroAgenda("Google Calendar devolveu nextPageToken repetido; paginação abortada.")
            vistos.add(page_token)
        else:
            raise ErroAgenda(f"Mais de {MAX_PAGINAS_EVENTOS} páginas de eventos; paginação abortada.")

        ocupados: list[Janela] = []
        for item in itens:
            ocupados.extend(parse_evento_google(item, dia_min=inicio, dia_max=fim))
        ocupados.sort(key=lambda j: (j.dia, j.inicio, j.fim))

        dias = _iterar_dias(inicio, fim)
        livres = derivar_janelas_livres(
            dias,
            ocupados=ocupados,
            sono=self._sono,
            refeicoes=self._refeicoes,
            expediente_estudo=self.expediente_estudo,
        )
        return livres, ocupados
