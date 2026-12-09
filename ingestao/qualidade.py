"""Checagens de qualidade e acompanhamento da bronze no Databricks ([7.11]).

Lê a tabela da bronze (`<catálogo>.<schema>.documentos_brutos`) e devolve, num dict só:
  - totais: linhas, PDFs distintos (hash) e tamanho total;
  - problemas: hash duplicado (mais de uma linha para o mesmo PDF) e licença fora de CC / domínio público;
  - temas: coletado contra a meta de `consultas.yaml`, temas sem documento e, se houver, a precisão
    estimada pela amostra rotulada (saída de `pesquisa/metricas/relevancia/analisar.py`);
  - distribuições por fonte, licença e dia (as mesmas consultas de `ingestao/sql/dashboard.sql`).

  - prata (`silver.documentos`): hash duplicado, licença fora de CC entre os aprovados, PDF aprovado sem texto
    (menos de `MIN_CARACTERES`), quantos o portão da prata reprovou e por quê;
  - documentos por camada (bronze, prata aprovada, ouro publicada).
"""

from ingestao import dados
from ingestao.busca import Tema
from ingestao.databricks import Databricks
from ingestao.fontes.base import licenca_aberta


def _int(valor) -> int:
    return int(valor) if valor not in (None, "") else 0


MIN_CARACTERES = 1000  # menos que isso num PDF aprovado: extração falhou (PDF escaneado, só imagem)


def consultas_prata(catalogo: str, tabela_bronze: str | None = None) -> dict[str, str]:
    prata, ouro = f"`{catalogo}`.silver.documentos", f"`{catalogo}`.gold"
    bronze = tabela_bronze or f"`{catalogo}`.bronze.documentos_brutos"
    return {
        "prata_totais": f"""
            SELECT count(*) AS documentos, count(DISTINCT content_sha256) AS distintos,
                   count_if(status_portao = 'aprovado') AS aprovados,
                   count_if(status_portao = 'aprovado' AND coalesce(num_caracteres, 0) < {MIN_CARACTERES}) AS aprovados_sem_texto,
                   count_if(coalesce(num_caracteres, 0) < {MIN_CARACTERES}) AS sem_texto
            FROM {prata}""",
        "prata_duplicados": f"""
            SELECT content_sha256 AS sha_prata, count(*) AS linhas FROM {prata}
            GROUP BY content_sha256 HAVING count(*) > 1""",
        "prata_licencas_aprovadas": f"""
            SELECT licenca AS licenca_prata, count(*) AS n FROM {prata} WHERE status_portao = 'aprovado' GROUP BY licenca""",
        "prata_motivos": f"""
            SELECT motivo, count(*) AS n FROM {prata} LATERAL VIEW explode(motivos_portao) m AS motivo
            WHERE status_portao <> 'aprovado' GROUP BY motivo ORDER BY n DESC""",
        "camadas": f"""
            SELECT 'bronze' AS camada, count(DISTINCT content_sha256) AS documentos FROM {bronze}
            UNION ALL SELECT 'prata', count_if(status_portao = 'aprovado') FROM {prata}
            UNION ALL SELECT 'ouro', count(DISTINCT content_sha256) FROM {ouro}.chunks
            WHERE versao_publicacao = (SELECT max_by(versao_publicacao, publicado_em) FROM {ouro}.manifestos
                                       WHERE aprovado_portao)""",
    }


def montar_prata(r: dict[str, list[dict]]) -> tuple[dict, list[str]]:
    t = r["prata_totais"][0] if r["prata_totais"] else {}
    licencas = {(l["licenca_prata"] or "sem_licenca"): _int(l["n"]) for l in r["prata_licencas_aprovadas"]}
    fora_de_cc = {lic: n for lic, n in licencas.items() if lic == "sem_licenca" or licenca_aberta(lic) != lic}
    prata = {
        "documentos": _int(t.get("documentos")), "aprovados": _int(t.get("aprovados")),
        "sem_texto": _int(t.get("sem_texto")), "aprovados_sem_texto": _int(t.get("aprovados_sem_texto")),
        "duplicados": [d["sha_prata"] for d in r["prata_duplicados"]],
        "licencas_fora_de_cc_aprovadas": fora_de_cc,
        "reprovados_por_motivo": {m["motivo"]: _int(m["n"]) for m in r["prata_motivos"]},
        "camadas": {c["camada"]: _int(c["documentos"]) for c in r["camadas"]},
    }
    problemas = []
    if prata["duplicados"]:
        problemas.append(f"prata: {len(prata['duplicados'])} hash(es) duplicado(s)")
    if fora_de_cc:
        problemas.append(f"prata: {sum(fora_de_cc.values())} aprovado(s) com licença fora de CC/domínio público")
    if prata["aprovados_sem_texto"]:
        problemas.append(f"prata: {prata['aprovados_sem_texto']} PDF(s) aprovado(s) sem texto extraído")
    return prata, problemas


def consultas(tabela: str) -> dict[str, str]:
    return {
        "totais": f"""
            SELECT count(*) AS linhas, count(DISTINCT content_sha256) AS pdfs,
                   coalesce(sum(tamanho_bytes), 0) AS bytes
            FROM {tabela}""",
        "duplicados": f"""
            SELECT content_sha256, count(*) AS linhas, collect_list(source_url) AS urls
            FROM {tabela} GROUP BY content_sha256 HAVING count(*) > 1 ORDER BY linhas DESC""",
        "por_licenca": f"SELECT licenca, count(*) AS n FROM {tabela} GROUP BY licenca ORDER BY n DESC",
        "por_tema": f"SELECT tema, count(DISTINCT content_sha256) AS n FROM {tabela} GROUP BY tema",
        "por_fonte": f"SELECT fonte, count(*) AS n FROM {tabela} GROUP BY fonte ORDER BY n DESC",
        "por_dia": f"""
            SELECT date(received_at) AS dia, count(*) AS n FROM {tabela}
            GROUP BY date(received_at) ORDER BY dia""",
    }


def avaliar(dbx: Databricks, temas: list[Tema], relevancia: dict | None = None, prata: bool = True) -> dict:
    """Roda as consultas na bronze (e na prata) do Databricks e monta o relatório de qualidade."""
    r = {nome: dados.consultar(dbx, sql) for nome, sql in consultas(dbx.tabela).items()}
    relatorio = montar(r, temas, relevancia)
    if prata:
        rp = {nome: dados.consultar(dbx, sql) for nome, sql in consultas_prata(dbx.catalogo, dbx.tabela).items()}
        relatorio["prata"], problemas = montar_prata(rp)
        relatorio["problemas"] += problemas
        relatorio["ok"] = not relatorio["problemas"]
    return relatorio


def montar(r: dict[str, list[dict]], temas: list[Tema], relevancia: dict | None = None) -> dict:
    """Parte pura (sem rede): transforma o resultado das consultas no relatório."""
    totais = r["totais"][0] if r["totais"] else {}
    duplicados = [{"content_sha256": d["content_sha256"], "linhas": _int(d["linhas"]), "urls": d.get("urls")}
                  for d in r["duplicados"]]
    licencas = {(l["licenca"] or "sem_licenca"): _int(l["n"]) for l in r["por_licenca"]}
    fora_de_cc = {lic: n for lic, n in licencas.items() if lic == "sem_licenca" or licenca_aberta(lic) != lic}

    coletados = {t["tema"]: _int(t["n"]) for t in r["por_tema"]}
    precisao = (relevancia or {}).get("por_tema", {})
    por_tema = {}
    for tema in temas:
        n = coletados.get(tema.id, 0)
        por_tema[tema.id] = {
            "coletados": n,
            "meta": tema.meta,
            "percentual_meta": round(100 * n / tema.meta, 1),
            "falta": max(tema.meta - n, 0),
            "precisao_estimada": (precisao.get(tema.id) or {}).get("precisao_acima_do_corte"),
        }
    sem_documento = [t for t, v in por_tema.items() if v["coletados"] == 0]
    fora_do_yaml = sorted(set(coletados) - {t.id for t in temas})

    problemas = []
    if duplicados:
        problemas.append(f"{len(duplicados)} PDF(s) com mais de uma linha (hash duplicado)")
    if fora_de_cc:
        problemas.append(f"{sum(fora_de_cc.values())} linha(s) com licença fora de CC/domínio público")
    avisos = []
    if sem_documento:
        avisos.append(f"temas sem documento: {', '.join(sem_documento)}")
    if fora_do_yaml:
        avisos.append(f"temas na bronze que não estão no consultas.yaml: {', '.join(fora_do_yaml)}")

    pdfs = _int(totais.get("pdfs"))
    meta_total = sum(t.meta for t in temas)
    return {
        "ok": not problemas,
        "problemas": problemas,
        "avisos": avisos,
        "totais": {
            "linhas": _int(totais.get("linhas")),
            "pdfs": pdfs,
            "megabytes": round(_int(totais.get("bytes")) / 1024 ** 2, 1),
            "meta": meta_total,
            "percentual_meta": round(100 * pdfs / meta_total, 1) if meta_total else None,
        },
        "duplicados": duplicados,
        "licencas_fora_de_cc": fora_de_cc,
        "por_tema": por_tema,
        "temas_sem_documento": sem_documento,
        "precisao_geral_estimada": (relevancia or {}).get("precisao_geral_acima_do_corte"),
        "por_licenca": licencas,
        "por_fonte": {f["fonte"]: _int(f["n"]) for f in r["por_fonte"]},
        "por_dia": {d["dia"]: _int(d["n"]) for d in r["por_dia"]},
    }
