"""PDFs em disco, endereçados pelo hash: dados/pdfs/ab/abcd....pdf. O mesmo conteúdo vira um arquivo só."""

import os
import tempfile
from pathlib import Path

from ingestao.bronze import PdfBaixado


class ArmazemPdf:
    def __init__(self, raiz: Path):
        self.raiz = raiz

    @staticmethod
    def relativo(sha256: str) -> str:
        return f"{sha256[:2]}/{sha256}.pdf"

    def salvar(self, pdf: PdfBaixado) -> str:
        relativo = self.relativo(pdf.sha256)
        destino = self.raiz / relativo
        if not destino.exists():
            destino.parent.mkdir(parents=True, exist_ok=True)
            # grava num temporário e renomeia: um arquivo pela metade nunca fica com o nome final
            with tempfile.NamedTemporaryFile(dir=destino.parent, delete=False, suffix=".tmp") as tmp:
                try:
                    tmp.write(pdf.conteudo)
                except BaseException:  # disco cheio, interrupção: não deixa .tmp órfão
                    tmp.close()
                    os.unlink(tmp.name)
                    raise
            os.replace(tmp.name, destino)
        return relativo

    def ler(self, relativo: str) -> bytes:
        return (self.raiz / relativo).read_bytes()
