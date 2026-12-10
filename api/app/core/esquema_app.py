"""Inicialização do schema operacional a partir das migrações canônicas."""

from threading import Lock

import psycopg

from app.core.config import API_DIR

_SQL_APP = API_DIR.parent / "scripts" / "sql" / "app"
_ESQUEMA_PRONTO: set[str] = set()
_trava = Lock()


def aplicar_esquema_app(conn) -> None:
    arquivos = ("001_material_trechos.sql", "002_estudantes_e_contas.sql", "003_jornada.sql")
    if not _SQL_APP.is_dir():
        # A imagem da API usa o banco provisionado por make migrate.
        raise RuntimeError("Aplique as migrações de scripts/sql/app antes de iniciar a API.")
    linhas = (linha for arquivo in arquivos for linha in (_SQL_APP / arquivo).read_text(encoding="utf-8").splitlines())
    # Os arquivos também rodam isoladamente no psql. Aqui a transação pertence ao chamador.
    conn.execute("\n".join(linha for linha in linhas if linha.strip() not in {"BEGIN;", "COMMIT;"}))


def garantir_esquema_app(url: str) -> None:
    with _trava:
        if url in _ESQUEMA_PRONTO:
            return
        with psycopg.connect(url, autocommit=True, connect_timeout=3) as conn:
            pronta = "SELECT to_regclass('app.jornada_claims_escrita') IS NOT NULL"
            if not conn.execute(pronta).fetchone()[0]:
                conn.execute("SET lock_timeout = '5s'")
                conn.execute("SELECT pg_advisory_lock(hashtextextended('studybuddy:esquema-app', 0))")
                if not conn.execute(pronta).fetchone()[0]:
                    with conn.transaction():
                        aplicar_esquema_app(conn)
        _ESQUEMA_PRONTO.add(url)
