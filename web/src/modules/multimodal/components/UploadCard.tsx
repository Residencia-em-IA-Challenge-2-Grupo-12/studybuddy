"use client";

import { useEffect, useRef, useState } from "react";
import type { ChangeEvent, DragEvent } from "react";
import { ApiError, consultarSaude, ehCancelamento, type EstadoSaude } from "@/lib/api";
import { BloqueioError } from "@/lib/veredito";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { EstadoBloqueio, causaDoBloqueio } from "@/modules/fluxo/components/EstadoBloqueio";
import { FIXTURES_MOCK, extrairDocumento, extrairPorFixtureMock, modoApiAtual } from "../service";
import type { ResultadoExtracao } from "../types";
import { LIMITES_ARQUIVO, validarArquivoUpload } from "../validacao";

interface UploadCardProps {
  onExtraido: (resultado: ResultadoExtracao) => void;
  aoAbrirManual?: () => void;
}

export function UploadCard({ onExtraido, aoAbrirManual }: UploadCardProps) {
  const inputArquivoRef = useRef<HTMLInputElement | null>(null);
  const inputCameraRef = useRef<HTMLInputElement | null>(null);
  const requisicao = useRef<AbortController | null>(null);
  const arquivoPendente = useRef<{ file: File; tipo: "pdf" | "imagem" } | null>(null);

  const [arrastando, setArrastando] = useState(false);
  const [pedido, setPedido] = useState("");
  const [erro, setErro] = useState<unknown>();
  const [recusa, setRecusa] = useState<{ frase: string; causa: string } | null>(null);
  const [temArquivoPendente, setTemArquivoPendente] = useState(false);
  const [avisoCancelamento, setAvisoCancelamento] = useState("");
  const [carregando, setCarregando] = useState(false);
  const [nomeSelecionado, setNomeSelecionado] = useState<string | null>(null);
  const [saude, setSaude] = useState<EstadoSaude>();
  const [erroSaude, setErroSaude] = useState<unknown>();
  const [verificandoSaude, setVerificandoSaude] = useState(false);

  const modo = modoApiAtual();

  async function verificarServico(signal?: AbortSignal) {
    if (modo !== "real") return;
    setVerificandoSaude(true);
    try {
      const estado = await consultarSaude(signal);
      if (!signal?.aborted) {
        setSaude(estado);
        setErroSaude(undefined);
      }
    } catch (falha) {
      if (!signal?.aborted && !ehCancelamento(falha)) {
        setSaude(undefined);
        setErroSaude(falha);
      }
    } finally {
      if (!signal?.aborted) setVerificandoSaude(false);
    }
  }

  useEffect(() => {
    const controle = new AbortController();
    void verificarServico(controle.signal);
    return () => {
      controle.abort();
      requisicao.current?.abort();
      arquivoPendente.current = null;
    };
  }, [modo]);

  async function enviarExtracao(file: File, tipo: "pdf" | "imagem") {
    if (requisicao.current) return;
    const controle = new AbortController();
    requisicao.current = controle;
    setErro(undefined);
    setRecusa(null);
    setAvisoCancelamento("");
    setNomeSelecionado(file.name);
    setCarregando(true);
    try {
      const resultado = await extrairDocumento(file, tipo, pedido, controle.signal);
      if (!controle.signal.aborted) {
        arquivoPendente.current = null;
        setTemArquivoPendente(false);
        onExtraido(resultado);
      }
    } catch (e) {
      if (controle.signal.aborted || ehCancelamento(e)) {
        setAvisoCancelamento("Processamento cancelado.");
        return;
      }
      if (e instanceof BloqueioError) {
        arquivoPendente.current = null;
        setTemArquivoPendente(false);
        setRecusa({ frase: e.mensagem, causa: causaDoBloqueio(e.categoria, "pedido") });
        return;
      }
      if (e instanceof ApiError && (e.status === 400 || e.status === 413 || e.status === 422)) {
        arquivoPendente.current = null;
        setTemArquivoPendente(false);
        setRecusa({
          frase: e.detail,
          causa: "O arquivo foi recusado pelas regras de validação ou segurança do upload.",
        });
        return;
      }
      const recuperavel = e instanceof ApiError ? e.recuperavel : true;
      if (recuperavel) {
        arquivoPendente.current = { file, tipo };
        setTemArquivoPendente(true);
      } else {
        arquivoPendente.current = null;
        setTemArquivoPendente(false);
      }
      setErro(e);
    } finally {
      if (requisicao.current === controle) {
        requisicao.current = null;
        if (!controle.signal.aborted) setCarregando(false);
      }
    }
  }

  async function processarArquivo(file: File) {
    if (requisicao.current) return;
    setErro(undefined);
    setRecusa(null);
    setAvisoCancelamento("");
    arquivoPendente.current = null;
    setTemArquivoPendente(false);
    setNomeSelecionado(file.name);
    setCarregando(true);
    const check = await validarArquivoUpload(file);
    if (!check.valido) {
      setCarregando(false);
      setRecusa({
        frase: check.erro ?? "O arquivo não atende aos limites aceitos para envio.",
        causa: "O arquivo foi recusado antes do envio pelas regras locais de segurança.",
      });
      return;
    }
    setCarregando(false);
    await enviarExtracao(file, check.tipo);
  }

  async function testarFixture(fixtureId: string) {
    setErro(undefined);
    setRecusa(null);
    setAvisoCancelamento("");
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

  const modeloIndisponivel = modo === "real" && saude && saude.ollama !== "ok" && saude.ollama !== "mock";

  return (
    <section className="sb-card sb-stack" aria-label="Upload de PDF ou imagem">
      {erroSaude !== undefined && erro === undefined && (
        <AvisoErro
          titulo="API indisponível para envio de documentos"
          erro={erroSaude}
          mensagem="Não foi possível conectar ao servidor para enviar documentos."
          tentarNovamente={() => { void verificarServico(); }}
          rotuloTentativa={verificandoSaude ? "Verificando…" : "Verificar conexão"}
          desabilitarTentativa={verificandoSaude || carregando}
          acoes={aoAbrirManual ? (
            <button type="button" className="botao" onClick={aoAbrirManual}>
              Cadastrar manualmente
            </button>
          ) : undefined}
        />
      )}

      {modeloIndisponivel && erro === undefined && (
        <div className="aviso-servico" role="status">
          <strong>Serviço de modelos (Ollama) indisponível</strong>
          <p className="texto-menor">
            A leitura de imagens/PDFs escaneados e a indexação vetorial na confirmação exigem o Ollama ativo no servidor. Você pode cadastrar materiais manualmente enquanto o modelo estiver fora do ar.
          </p>
          <div className="acoes">
            <button
              type="button"
              className="botao"
              disabled={verificandoSaude || carregando}
              onClick={() => { void verificarServico(); }}
            >
              {verificandoSaude ? "Verificando…" : "Verificar novamente"}
            </button>
            {aoAbrirManual && (
              <button type="button" className="botao" onClick={aoAbrirManual}>
                Cadastrar manualmente
              </button>
            )}
          </div>
        </div>
      )}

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
        <p className="sb-dropzone-title" role={carregando ? "status" : undefined}>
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
          {carregando && requisicao.current && (
            <button type="button" className="sb-btn" onClick={() => {
              requisicao.current?.abort();
              requisicao.current = null;
              setCarregando(false);
              setNomeSelecionado(null);
              setAvisoCancelamento("Processamento cancelado.");
            }}>Cancelar processamento</button>
          )}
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

      {avisoCancelamento && <p className="secundario" role="status">{avisoCancelamento}</p>}

      {recusa && <EstadoBloqueio frase={recusa.frase} causa={recusa.causa} />}

      {erro !== undefined && (
        <AvisoErro
          titulo="Extração indisponível"
          erro={erro}
          mensagem="A extração está indisponível agora. Você pode cadastrar o material manualmente."
          tentarNovamente={
            temArquivoPendente && !carregando
              ? () => {
                  if (arquivoPendente.current) {
                    void enviarExtracao(arquivoPendente.current.file, arquivoPendente.current.tipo);
                  }
                }
              : undefined
          }
          rotuloTentativa="Tentar extrair novamente"
          acoes={aoAbrirManual ? (
            <button type="button" className="botao" onClick={aoAbrirManual}>
              Cadastrar manualmente
            </button>
          ) : undefined}
        />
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
