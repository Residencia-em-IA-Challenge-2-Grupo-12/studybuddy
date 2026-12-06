#!/usr/bin/env python3
"""Gera os DTOs TypeScript a partir dos esquemas publicados nas rotas /api/v1."""

import argparse
import json
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB.parent / "api"))

from app.main import app  # noqa: E402


def tipo(esquema: dict) -> str:
    if "$ref" in esquema:
        return esquema["$ref"].rsplit("/", 1)[1]
    if "const" in esquema:
        return json.dumps(esquema["const"], ensure_ascii=False)
    if "enum" in esquema:
        return " | ".join(tipo({"const": valor}) for valor in esquema["enum"])
    for uniao in ("anyOf", "oneOf"):
        if uniao in esquema:
            return " | ".join(tipo(parte) for parte in esquema[uniao])

    formato = esquema.get("format")
    if formato == "binary" or esquema.get("contentMediaType") == "application/octet-stream":
        return "Blob"
    categoria = esquema.get("type")
    if categoria == "array":
        return f"Array<{tipo(esquema['items'])}>"
    if categoria == "object":
        adicionais = esquema.get("additionalProperties", True)
        if "properties" not in esquema:
            valor = tipo(adicionais if isinstance(adicionais, dict) else {})
            chaves = esquema.get("propertyNames", {})
            if "enum" in chaves:
                return f"Partial<Record<{tipo(chaves)}, {valor}>>"
            return f"Record<string, {valor}>"
        obrigatorios = set(esquema.get("required", []))
        linhas = [
            f"  {nome}{'' if nome in obrigatorios else '?'}: {tipo(campo)};"
            for nome, campo in esquema["properties"].items()
        ]
        return "{\n" + "\n".join(linhas) + "\n}"
    return {"integer": "number", "number": "number", "string": "string", "null": "null",
            "boolean": "boolean", None: "unknown"}[categoria]


def referencias(esquema):
    if isinstance(esquema, dict):
        if "$ref" in esquema:
            yield esquema["$ref"].rsplit("/", 1)[1]
        for valor in esquema.values():
            yield from referencias(valor)
    elif isinstance(esquema, list):
        for valor in esquema:
            yield from referencias(valor)


def gerar() -> str:
    spec = app.openapi()
    componentes = spec["components"]["schemas"]
    rotas = {caminho: rotas for caminho, rotas in spec["paths"].items() if caminho.startswith("/api/v1/")}
    pendentes = set(referencias(rotas))
    usados = set()
    while pendentes:
        nome = pendentes.pop()
        if nome not in usados:
            usados.add(nome)
            pendentes.update(referencias(componentes[nome]))
    aliases = {
        "CriarPreviaIn-Input": "CriarPreviaIn",
        "MaterialOut-Output": "MaterialOut",
        "PerfilIn-Input": "PerfilIn",
        "TurnoIn-Input": "TurnoIn",
    }
    # O FastAPI qualifica nomes de modelos compartilhados com outros roteadores.
    nomes = {}
    for componente in usados:
        nome = componente.removeprefix("app__modules__jornada__schemas__")
        nomes[componente] = aliases.get(nome, nome.replace("-", ""))
    linhas = ["// Gerado por scripts/gerar-contrato-jornada.py a partir do OpenAPI.", ""]
    for nome in sorted(usados, key=nomes.__getitem__):
        esquema = componentes[nome]
        representacao = tipo(esquema)
        for original, novo in nomes.items():
            if original != novo:
                representacao = representacao.replace(original, novo)
        if nome == "JsonValue":
            representacao = "null | boolean | number | string | JsonValue[] | { [chave: string]: JsonValue }"
        linhas.extend((f"export type {nomes[nome]} = {representacao};", ""))
    turno = rotas["/api/v1/mentor/turnos"]["post"]["responses"]["200"]["content"]["application/json"]["schema"]
    linhas.extend((f"export type TurnoOut = {tipo(turno)};", ""))
    return "\n".join(linhas)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    destino = WEB / "src" / "lib" / "contrato-jornada.ts"
    conteudo = gerar()
    if args.check:
        if not destino.exists() or destino.read_text(encoding="utf-8") != conteudo:
            sys.exit("contrato-jornada.ts diverge do OpenAPI. Rode scripts/gerar-contrato-jornada.py.")
    else:
        destino.write_text(conteudo, encoding="utf-8")


if __name__ == "__main__":
    main()
