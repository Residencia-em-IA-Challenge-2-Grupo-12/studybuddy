"use client";

import { useEffect, useState } from "react";
import { confirmarExtracao, modoApiAtual } from "../service";
import type { AcervoConfirmado, JanelaExtraida, Material, ResultadoExtracao } from "../types";
import { AcervoConfirmadoView } from "./AcervoConfirmadoView";
import { RevisaoExtracao } from "./RevisaoExtracao";
import { UploadCard } from "./UploadCard";

type Passo = "upload" | "revisao" | "acervo";

const STORAGE_KEY = "studybuddy.multimodal.acervo.v1";

const ACERVO_VAZIO: AcervoConfirmado = {
  materiais: [],
  janelas: [],
  documentos: [],
};

export function FluxoUploadConfirmacao() {
  const [passo, setPasso] = useState<Passo>("upload");
  const [resultadoAtual, setResultadoAtual] = useState<ResultadoExtracao | null>(null);
  const [extracaoSeq, setExtracaoSeq] = useState(0);
  const [acervo, setAcervo] = useState<AcervoConfirmado>(ACERVO_VAZIO);
  const [erroConfirmacao, setErroConfirmacao] = useState<string | null>(null);

  const modo = modoApiAtual();

  useEffect(() => {
    try {
      const salvo = window.localStorage.getItem(STORAGE_KEY);
      if (salvo) {
        setAcervo(JSON.parse(salvo) as AcervoConfirmado);
      }
    } catch {
      // ignora erro de leitura do localStorage
    }
  }, []);

  function salvarAcervo(proximo: AcervoConfirmado) {
    setAcervo(proximo);
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(proximo));
    } catch {
      // ignora erro de cota do localStorage
    }
  }

  function aoExtrair(resultado: ResultadoExtracao) {
    setResultadoAtual(resultado);
    setExtracaoSeq((n) => n + 1);
    setPasso("revisao");
  }

  function chaveJanela(j: JanelaExtraida): string {
    return `${j.janela.dia}|${j.janela.inicio}|${j.janela.fim}|${j.tipo}|${j.descricao.trim()}`;
  }

  async function aoConfirmar(novosMateriais: Material[], novasJanelas: JanelaExtraida[]) {
    setErroConfirmacao(null);
    if (resultadoAtual) {
      try {
        await confirmarExtracao(resultadoAtual.documento, novosMateriais, novasJanelas);
      } catch (e) {
        setErroConfirmacao(e instanceof Error ? e.message : "Falha ao salvar os itens confirmados.");
        return;
      }
    }

    const mapaMat = new Map(acervo.materiais.map((m) => [m.id, m]));
    for (const m of novosMateriais) {
      mapaMat.set(m.id, m);
    }

    const mapaJan = new Map(acervo.janelas.map((j) => [chaveJanela(j), j]));
    for (const j of novasJanelas) {
      mapaJan.set(chaveJanela(j), j);
    }

    const docs = resultadoAtual
      ? [...acervo.documentos.filter((d) => d.id !== resultadoAtual.documento.id), resultadoAtual.documento]
      : acervo.documentos;

    const proximo: AcervoConfirmado = {
      materiais: Array.from(mapaMat.values()),
      janelas: Array.from(mapaJan.values()),
      documentos: docs,
    };
    salvarAcervo(proximo);
    setPasso("acervo");
  }

  function removerMaterial(id: string) {
    salvarAcervo({
      ...acervo,
      materiais: acervo.materiais.filter((m) => m.id !== id),
    });
  }

  function removerJanela(idx: number) {
    salvarAcervo({
      ...acervo,
      janelas: acervo.janelas.filter((_, i) => i !== idx),
    });
  }

  function limparAcervo() {
    salvarAcervo(ACERVO_VAZIO);
  }

  return (
    <main className="sb-shell">
      <header className="sb-header">
        <div>
          <h1 className="sb-title">Entrada Multimodal — Upload e Confirmação</h1>
          <p className="sb-subtitle">
            Envie ementas, cronogramas ou fotos de horários. Você revisa as evidências e escolhe o que
            entra no acervo.
          </p>
        </div>
        <span className="sb-mode-badge" data-mode={modo}>
          {modo === "mock" ? "Modo Mock · ExtratorFake" : "Modo API Real"}
        </span>
      </header>

      <nav className="sb-stepper" aria-label="Etapas do fluxo">
        <button
          type="button"
          className="sb-step"
          data-active={passo === "upload"}
          data-done={passo !== "upload"}
          onClick={() => setPasso("upload")}
        >
          <span className="sb-step-num">Passo 1</span>
          <span>Upload</span>
        </button>
        <button
          type="button"
          className="sb-step"
          data-active={passo === "revisao"}
          data-done={passo === "acervo"}
          disabled={!resultadoAtual}
          onClick={() => resultadoAtual && setPasso("revisao")}
        >
          <span className="sb-step-num">Passo 2</span>
          <span>Revisão</span>
        </button>
        <button
          type="button"
          className="sb-step"
          data-active={passo === "acervo"}
          data-done={false}
          onClick={() => setPasso("acervo")}
        >
          <span className="sb-step-num">Passo 3</span>
          <span>Acervo ({acervo.materiais.length})</span>
        </button>
      </nav>

      {erroConfirmacao && (
        <div className="sb-alert sb-alert-danger" role="alert">
          <strong>Não foi possível confirmar:</strong> {erroConfirmacao}
        </div>
      )}

      {passo === "upload" && <UploadCard onExtraido={aoExtrair} />}

      {passo === "revisao" && resultadoAtual && (
        <RevisaoExtracao
          key={`${extracaoSeq}-${resultadoAtual.documento.id}`}
          resultado={resultadoAtual}
          onVoltarUpload={() => setPasso("upload")}
          onConfirmarParaAcervo={aoConfirmar}
        />
      )}

      {passo === "acervo" && (
        <AcervoConfirmadoView
          acervo={acervo}
          onNovoUpload={() => setPasso("upload")}
          onRemoverMaterial={removerMaterial}
          onRemoverJanela={removerJanela}
          onLimparAcervo={limparAcervo}
        />
      )}
    </main>
  );
}
