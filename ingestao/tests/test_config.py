import os

from ingestao import config


def test_env_tira_aspas_dos_valores(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABRICKS_HOST", raising=False)
    monkeypatch.delenv("INGESTAO_CONTATO_EMAIL", raising=False)
    arquivo = tmp_path / ".env"
    arquivo.write_text('DATABRICKS_HOST="https://dbc.cloud.databricks.com"\nINGESTAO_CONTATO_EMAIL=\'a@b.com\'\n')
    config._carregar_env(arquivo)
    assert os.environ["DATABRICKS_HOST"] == "https://dbc.cloud.databricks.com"
    assert os.environ["INGESTAO_CONTATO_EMAIL"] == "a@b.com"


def test_catalogo_databricks_padrao_e_studybuddy(monkeypatch):
    monkeypatch.delenv("DATABRICKS_CATALOG", raising=False)
    monkeypatch.delenv("DATABRICKS_SCHEMA", raising=False)
    monkeypatch.setattr(config, "_carregar_env", lambda _caminho: None)
    cfg = config.carregar()
    assert cfg.databricks_catalogo == "studybuddy"
    assert cfg.databricks_schema == "bronze"
