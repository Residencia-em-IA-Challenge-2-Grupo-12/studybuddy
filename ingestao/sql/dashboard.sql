-- Consultas do dashboard da bronze no Databricks SQL ([7.11]).
-- Cada bloco vira uma visualização; são as mesmas consultas de `python -m ingestao qualidade`.
-- Troque `studybuddy` se o catálogo for outro (DATABRICKS_CATALOG).

-- Documentos por camada
SELECT 'bronze' AS camada, count(DISTINCT content_sha256) AS documentos FROM studybuddy.bronze.documentos_brutos
UNION ALL
SELECT 'prata', count(*) FROM studybuddy.silver.documentos WHERE status_portao = 'aprovado'
UNION ALL
SELECT 'ouro', count(DISTINCT content_sha256) FROM studybuddy.gold.chunks
WHERE versao_publicacao = (SELECT max_by(versao_publicacao, publicado_em) FROM studybuddy.gold.manifestos WHERE aprovado_portao);

-- Documentos por tema e fonte
SELECT tema, fonte, count(DISTINCT content_sha256) AS documentos
FROM studybuddy.bronze.documentos_brutos GROUP BY tema, fonte ORDER BY tema, documentos DESC;

-- Crescimento por dia (acumulado)
SELECT dia, n, sum(n) OVER (ORDER BY dia) AS acumulado
FROM (SELECT date(received_at) AS dia, count(*) AS n FROM studybuddy.bronze.documentos_brutos GROUP BY 1)
ORDER BY dia;

-- Licenças
SELECT coalesce(licenca, 'sem_licenca') AS licenca, count(*) AS documentos
FROM studybuddy.bronze.documentos_brutos GROUP BY 1 ORDER BY documentos DESC;

-- Tamanho total (MB)
SELECT round(sum(tamanho_bytes) / 1024 / 1024, 1) AS megabytes FROM studybuddy.bronze.documentos_brutos;

-- Checagem: hash duplicado (deve voltar vazio)
SELECT content_sha256, count(*) AS linhas, collect_list(source_url) AS urls
FROM studybuddy.bronze.documentos_brutos GROUP BY content_sha256 HAVING count(*) > 1;

-- Checagem: licença fora de CC / domínio público (deve voltar vazio)
SELECT licenca, count(*) AS documentos FROM studybuddy.bronze.documentos_brutos
WHERE licenca IS NULL OR NOT (lower(licenca) LIKE 'cc%' OR lower(licenca) IN ('public-domain', 'pd'))
GROUP BY licenca;
