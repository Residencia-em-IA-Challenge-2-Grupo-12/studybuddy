#!/usr/bin/env python3
"""Carrega uma agenda sintética, substituindo os dados da instância CalendarPit indicada."""

import argparse
import json
import os
from datetime import date, datetime, timedelta
from http.client import HTTPConnection, HTTPSConnection
from pathlib import Path
from urllib.parse import urlsplit

FIXTURE = Path(__file__).resolve().parents[1] / "api/tests/fixtures/calendarios_densos.json"


def preparar_fixture(persona: str, semana: date, cliente: dict | None = None) -> dict:
    bruta = json.loads(FIXTURE.read_text(encoding="utf-8"))
    agenda = bruta["personas"][persona]
    delta = semana - date.fromisoformat(bruta["semana_inicio"])
    calendar_id = agenda["calendars"][0]["id"]
    eventos = agenda["events"] + [evento | {"calendarId": calendar_id} for evento in bruta["casos_limite"]]
    for evento in eventos:
        for campo in ("start", "end", "originalStartTime"):
            if campo not in evento:
                continue
            instante = evento[campo]
            if "dateTime" in instante:
                instante["dateTime"] = (datetime.fromisoformat(instante["dateTime"]) + delta).isoformat()
            elif "date" in instante:
                instante["date"] = (date.fromisoformat(instante["date"]) + delta).isoformat()
        privadas = evento.get("extendedProperties", {}).get("private", {})
        if "studybuddySemana" in privadas:
            privadas["studybuddySemana"] = semana.isoformat()
    return agenda | {"events": eventos, "clients": [cliente] if cliente else []}


def semear(origem: str, fixture: dict, *, permitir_remoto: bool = False) -> None:
    url = urlsplit(origem)
    if (
        url.scheme not in ("http", "https") or not url.hostname or url.username is not None
        or url.path not in ("", "/") or url.query or url.fragment
    ):
        raise ValueError("Informe a origem HTTP(S) do CalendarPit, sem caminho ou credenciais.")
    if url.scheme == "http" and url.hostname not in {"127.0.0.1", "localhost", "::1", "calendarpit"} and not permitir_remoto:
        raise ValueError("HTTP remoto exige --permitir-remoto.")
    conectar = HTTPSConnection if url.scheme == "https" else HTTPConnection
    conn = conectar(url.hostname, port=url.port, timeout=10)
    try:
        conn.request("POST", "/__calendarpit/fixtures", json.dumps(fixture).encode(), {
            "Content-Type": "application/json",
        })
        resposta = conn.getresponse()
        if not 200 <= resposta.status < 300:
            raise ValueError(f"CalendarPit recusou a fixture (HTTP {resposta.status}).")
    finally:
        conn.close()


def main() -> None:
    hoje = date.today()
    argumentos = argparse.ArgumentParser(description=__doc__)
    argumentos.add_argument("--origem", default=os.getenv("CALENDARPIT_ORIGIN") or "http://127.0.0.1:4173")
    argumentos.add_argument("--persona", choices=("ana", "bruno"), required=True)
    argumentos.add_argument("--semana-inicio", type=date.fromisoformat, default=hoje - timedelta(days=hoje.weekday()))
    argumentos.add_argument("--client-id", default=os.getenv("CALENDARPIT_CLIENT_ID"))
    argumentos.add_argument("--permitir-remoto", action="store_true", help="Permite uma origem HTTP remota.")
    argumentos.add_argument("--redirect-uri", default=os.getenv("CALENDARPIT_REDIRECT_URI"))
    args = argumentos.parse_args()
    if args.semana_inicio.weekday() != 0:
        argumentos.error("--semana-inicio deve ser uma segunda-feira.")
    client_secret = os.getenv("CALENDARPIT_CLIENT_SECRET")
    credenciais = (args.client_id, client_secret, args.redirect_uri)
    if any(credenciais) and not all(credenciais):
        argumentos.error("Informe client ID, secret e redirect URI juntos.")
    cliente = (
        {"id": args.client_id, "secret": client_secret, "redirectUris": [args.redirect_uri]}
        if all(credenciais) else None
    )
    try:
        fixture = preparar_fixture(args.persona, args.semana_inicio, cliente)
        semear(args.origem, fixture, permitir_remoto=args.permitir_remoto)
    except (OSError, ValueError) as erro:
        if isinstance(erro, OSError):
            argumentos.exit(1, "Não foi possível conectar ao CalendarPit.\n")
        argumentos.exit(1, f"{erro}\n")
    print(f"{args.persona}: {len(fixture['events'])} eventos na semana de {args.semana_inicio}.")


if __name__ == "__main__":
    main()
