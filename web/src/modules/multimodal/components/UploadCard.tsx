"use client";

import { useRef, useState } from "react";
import type { ChangeEvent, DragEvent } from "react";
import { FIXTURES_MOCK, extrairDocumento, extrairPorFixtureMock, modoApiAtual } from "../service";
import type { ResultadoExtracao } from "../types";
import { LIMITES_ARQUIVO, validarArquivoUpload } from "../validacao";

interface UploadCardProps {
  onExtraido: (resultado: ResultadoExtracao) => void;
}

export function UploadCard({ onExtraido }: UploadCardProps) {
  const inputArquivoRef = useRef<HTMLInputElement | null>(null);
  const inputCameraRef = useRef<HTMLInputElement | null>(null);

  const [arrastando, setArrastando] = useState(false);
  const [pedido, setPedido] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  const [carregando, setCarregando] = useState(false);
  const [nomeSelecionado, setNomeSelecionado] = useState<string | null>(null);

  const modo = modoApiAtual();

  async function processarArquivo(file: File) {
    setErro(null);
    setNomeSelecionado(file.name);
    setCarregando(true);
    try {
      const check = await validarArquivoUpload(file);
      if (!check.valido) {
        setErro(check.erro);
        return;
      }
      const resultado = await extrairDocumento(file, check.tipo, pedido);
      onExtraido(resultado);
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Falha ao processar o arquivo.");
    } finally {
      setCarregando(false);
    }
  }

  async function testarFixture(fixtureId: string) {
    setErro(null);
    setCarregando(true);
    try {
      const resultado = await extrairPorFixtureMock(fixtureId);
      onExtraido(resultado);
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Falha ao carregar fixture de exemplo.");
    } finally {
      setCarregando(false);
    }
  }

  function aoEscolherInput(ev: ChangeEvent<HTMLInputElement>) {
    const file = ev.target.files?.[0];
    ev.target.value = "";
    if (file) {
      void processarArquivo(file);
    }
  }

  function aoSoltar(ev: DragEvent<HTMLDivElement>) {
    ev.preventDefault();
    setArrastando(false);
    const file = ev.dataTransfer.files?.[0];
    if (file) {
      void processarArquivo(file);
    }
  }

  return (
    <section className="sb-card sb-stack" aria-label="Upload de PDF ou imagem">
      <div
        className="sb-dropzone"
        data-dragging={arrastando}
        onDragOver={(ev) => {
          ev.preventDefault();
          setArrastando(true);
        }}
        onDragLeave={() => setArrastando(false)}
        onDrop={aoSoltar}
      >
        <p className="sb-dropzone-title">
          {carregando
            ? `Analisando ${nomeSelecionado ?? "documento"}...`
            : "Arraste um PDF ou foto do quadro/calendário aqui"}
        </p>
        <p className="sb-dropzone-hint">
          Nada entra na sua grade automaticamente: você revisa e confirma cada item antes de salvar no acervo.
        </p>

        <input
          ref={inputArquivoRef}
          type="file"
          className="sb-sr-only"
          accept="application/pdf,image/png,image/jpeg,image/webp"
          onChange={aoEscolherInput}
          aria-label="Selecionar PDF ou imagem"
        />
        <input
          ref={inputCameraRef}
          type="file"
          className="sb-sr-only"
          accept="image/*"
          capture="environment"
          onChange={aoEscolherInput}
          aria-label="Tirar foto com a câmera"
        />

        <div className="sb-actions">
          <button
            type="button"
            className="sb-btn sb-btn-primary"
            disabled={carregando}
            onClick={() => inputArquivoRef.current?.click()}
          >
            Selecionar PDF ou imagem
          </button>
          <button
            type="button"
            className="sb-btn"
            disabled={carregando}
            onClick={() => inputCameraRef.current?.click()}
          >
            Usar câmera
          </button>
        </div>
      </div>

      <div>
        <label htmlFor="pedido-upload" className="sb-label">
          Observação opcional (ex.: &quot;focar nas provas da próxima semana&quot;)
        </label>
        <input
          id="pedido-upload"
          type="text"
          className="sb-input"
          value={pedido}
          onChange={(e) => setPedido(e.target.value)}
          placeholder="Opcional: contexto de estudo que acompanha o arquivo"
          maxLength={300}
        />
      </div>

      {erro && (
        <div className="sb-alert sb-alert-danger" role="alert">
          <strong>Arquivo recusado:</strong> {erro}
        </div>
      )}

      <div className="sb-alert sb-alert-info">
        <strong>Limites de segurança:</strong>
        <ul className="sb-limits">
          <li>
            Tipos aceitos pelo conteúdo real: PDF, PNG, JPEG ou WEBP (até{" "}
            {(LIMITES_ARQUIVO.maxBytes / (1024 * 1024)).toFixed(0)} MiB).
          </li>
          <li>
            PDFs até {LIMITES_ARQUIVO.maxPaginasPdf} páginas (sem senha e sem JavaScript/conteúdo ativo).
          </li>
          <li>
            Imagens com no mínimo {LIMITES_ARQUIVO.minLadoPx}px por lado e até{" "}
            {(LIMITES_ARQUIVO.maxPixels / 1_000_000).toFixed(0)} megapixels.
          </li>
        </ul>
      </div>

      {modo === "mock" && (
        <div className="sb-stack">
          <div>
            <strong>Testar sem arquivo (exemplos do ExtratorFake):</strong>
          </div>
          <div className="sb-fixtures-grid">
            {FIXTURES_MOCK.map((fx) => (
              <button
                key={fx.id}
                type="button"
                className="sb-fixture-btn"
                disabled={carregando}
                onClick={() => void testarFixture(fx.id)}
              >
                <span>
                  {fx.rotulo} ({fx.tipo.toUpperCase()})
                </span>
                <small>{fx.descricao}</small>
              </button>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
