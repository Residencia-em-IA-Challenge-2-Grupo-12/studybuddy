"""Fila e bronze em memória, com as mesmas regras das tabelas (URL e DOI únicos, status, tentativas)."""

from ingestao.db import Cursor


class FilaMemoria:
    def __init__(self):
        self.linhas: dict[int, dict] = {}
        self.cursores: dict[tuple, Cursor] = {}

    def inserir(self, candidatos, tema, run_id=None):
        novos = 0
        for c in candidatos:
            if any(l["c"].source_url == c.source_url or (c.doi and l["c"].doi == c.doi) for l in self.linhas.values()):
                continue
            self.linhas[len(self.linhas) + 1] = {"c": c, "tema": tema, "nota": None, "status": "pendente",
                                                 "tentativas": 0, "motivo": None}
            novos += 1
        return novos

    def cursor(self, fonte, tema, termo):
        return self.cursores.get((fonte, tema, termo), Cursor())

    def salvar_cursor(self, fonte, tema, termo, proximo):
        self.cursores[(fonte, tema, termo)] = Cursor(proximo, proximo is None)

    def sem_nota(self, tema, limite=512):
        return [(i, l["c"]) for i, l in self.linhas.items() if l["tema"] == tema and l["nota"] is None][:limite]

    def salvar_notas(self, notas):
        for i, nota in notas:
            self.linhas[i]["nota"] = nota

    def contar(self, tema, corte):
        do_tema = [l for l in self.linhas.values() if l["tema"] == tema]
        return len(do_tema), sum(1 for l in do_tema
                                 if l["nota"] is not None and l["nota"] >= corte and l["status"] != "rejeitado")

    def proximos(self, corte, limite, excluir_hosts=(), tema=None):
        fila = [(i, l) for i, l in self.linhas.items()
                if l["status"] == "pendente" and l["nota"] is not None and l["nota"] >= corte
                and l["c"].source_url.split("/")[2] not in excluir_hosts and tema in (None, l["tema"])]
        fila.sort(key=lambda par: -par[1]["nota"])
        return [(i, l["c"]) for i, l in fila][:limite]

    def marcar_ja_coletados(self, urls, dois):
        marcados = 0
        for linha in self.linhas.values():
            if linha["status"] == "pendente" and (linha["c"].source_url in urls or linha["c"].doi in dois):
                linha["status"], linha["motivo"] = "baixado", "ja_no_databricks"
                marcados += 1
        return marcados

    def marcar(self, candidato_id, status, motivo=None, max_tentativas=3):
        linha = self.linhas[candidato_id]
        linha["tentativas"] += 1
        linha["motivo"] = motivo
        if status == "transitorio":
            linha["status"] = "rejeitado" if linha["tentativas"] >= max_tentativas else "pendente"
        else:
            linha["status"] = status


class BronzeMemoria:
    def __init__(self):
        self.linhas = {}

    def gravar(self, candidato, pdf, run_id, caminho=None, candidato_id=None):
        chave = (pdf.url, pdf.sha256)
        if chave in self.linhas:
            return False
        self.linhas[chave] = {"candidato": candidato, "caminho": caminho, "candidato_id": candidato_id}
        return True
