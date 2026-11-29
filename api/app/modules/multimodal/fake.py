"""ExtratorFake ([6.1]): devolve as fixtures de extração sem chamar modelo local.

Permite que o frontend (`web`) e o Research Agent desenvolvam e testem o fluxo
multimodal sobre contratos `ResultadoExtracao` reais sem depender do Ollama.
"""

from __future__ import annotations

from pathlib import Path

from app.modules.agentes.contratos import DocumentoEnviado, ResultadoExtracao

FIXTURES_EXTRACAO_DIR = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "extracao"


class ExtratorFake:
    """Implementação fake de `ExtratorDocumentos` baseada nas fixtures JSON de `api/tests/fixtures/extracao/`."""

    def __init__(
        self,
        pasta_fixtures: Path | None = None,
        *,
        fallback_por_tipo: bool = False,
    ) -> None:
        self._pasta = Path(pasta_fixtures) if pasta_fixtures is not None else FIXTURES_EXTRACAO_DIR
        self._fallback_por_tipo = fallback_por_tipo
        self._por_nome: dict[str, ResultadoExtracao] = {}
        self._por_hash: dict[str, ResultadoExtracao] = {}
        self._por_id: dict[str, ResultadoExtracao] = {}
        self._por_arquivo: dict[str, ResultadoExtracao] = {}
        self._por_tipo: dict[str, ResultadoExtracao] = {}
        self._carregar()

    def _carregar(self) -> None:
        if not self._pasta.is_dir():
            return
        for caminho in sorted(self._pasta.glob("*.json")):
            resultado = ResultadoExtracao.model_validate_json(caminho.read_text(encoding="utf-8"))
            doc = resultado.documento
            self._por_nome[caminho.stem] = resultado
            self._por_hash[doc.hash] = resultado
            self._por_id[doc.id] = resultado
            self._por_arquivo[doc.nome_arquivo.lower()] = resultado
            self._por_tipo.setdefault(doc.tipo, resultado)

    def listar_fixtures(self) -> list[str]:
        """Devolve os nomes (stems) das fixtures carregadas em ordem alfabética."""
        return sorted(self._por_nome)

    def por_nome(self, nome: str) -> ResultadoExtracao:
        """Devolve uma cópia validada da fixture pelo nome (ex.: 'ementa_pdf')."""
        chave = nome.removesuffix(".json")
        if chave not in self._por_nome:
            disponiveis = ", ".join(self.listar_fixtures())
            raise KeyError(f"Fixture de extração '{nome}' não encontrada. Disponíveis: {disponiveis}")
        return self._por_nome[chave].model_copy(deep=True)

    def extrair(self, documento: DocumentoEnviado) -> ResultadoExtracao:
        """Resolve a fixture correspondente por hash, id, nome do arquivo ou (opcionalmente) tipo."""
        encontrado = (
            self._por_hash.get(documento.hash)
            or self._por_id.get(documento.id)
            or self._por_arquivo.get(documento.nome_arquivo.lower())
            or self._por_nome.get(Path(documento.nome_arquivo).stem.lower())
        )
        if encontrado is None and self._fallback_por_tipo:
            encontrado = self._por_tipo.get(documento.tipo)
        if encontrado is None:
            raise KeyError(
                f"Nenhuma fixture encontrada para documento id='{documento.id}', "
                f"arquivo='{documento.nome_arquivo}', tipo='{documento.tipo}'."
            )

        copia = encontrado.model_copy(deep=True)
        # Mantém o estudante_id e os metadados de quem chamou, preservando a validação de páginas.
        atualizado = copia.model_copy(update={"documento": documento.model_copy(deep=True)})
        return ResultadoExtracao.model_validate(atualizado.model_dump())
