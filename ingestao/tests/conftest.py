import pytest

PDF_MINIMO = (
    b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
)


@pytest.fixture
def pdf_minimo() -> bytes:
    return PDF_MINIMO


@pytest.fixture(autouse=True)
def dns_publico(monkeypatch):
    """Todo nome resolve para um IP público fixo: os testes não consultam DNS de verdade."""
    from ingestao import rede
    monkeypatch.setattr(rede, "_resolver", lambda host: ["93.184.216.34"])
