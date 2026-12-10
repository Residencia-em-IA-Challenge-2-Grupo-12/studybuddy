"use client";

import { useEffect, useRef, useState } from "react";

import { api, ApiError, consultarSaude, ehCancelamento, type EstadoSaude } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";

export type ExtracaoVoz = {
  transcricao: string;
  energia: number | null;
  estresse: number | null;
  horas_sono: number | null;
  campos_faltantes: ("energia" | "estresse" | "horas_sono")[];
};

type Gravacao = {
  cancelamento: AbortController;
  stream?: MediaStream;
  contexto?: AudioContext;
  processador?: AudioWorkletNode;
  partes: Float32Array[];
  amostras: number;
};

function liberarMicrofone(item: Gravacao) {
  item.stream?.getTracks().forEach((faixa) => faixa.stop());
  if (item.processador) {
    item.processador.port.onmessage = null;
    item.processador.port.close();
    item.processador.disconnect();
    item.processador = undefined;
  }
  if (item.contexto && item.contexto.state !== "closed") void item.contexto.close().catch(() => {});
}

function wav(item: Gravacao, taxa: number) {
  const dados = new DataView(new ArrayBuffer(44 + item.amostras * 2));
  function texto(posicao: number, valor: string) {
    for (let i = 0; i < valor.length; i++) dados.setUint8(posicao + i, valor.charCodeAt(i));
  }
  texto(0, "RIFF"); dados.setUint32(4, dados.byteLength - 8, true);
  texto(8, "WAVE"); texto(12, "fmt "); dados.setUint32(16, 16, true);
  dados.setUint16(20, 1, true); dados.setUint16(22, 1, true);
  dados.setUint32(24, taxa, true); dados.setUint32(28, taxa * 2, true);
  dados.setUint16(32, 2, true); dados.setUint16(34, 16, true);
  texto(36, "data"); dados.setUint32(40, dados.byteLength - 44, true);
  let posicao = 44;
  for (const parte of item.partes) {
    for (const amostra of parte) {
      dados.setInt16(posicao, Math.round(Math.max(-1, Math.min(1, amostra)) * 32767), true);
      posicao += 2;
    }
  }
  return new Blob([dados], { type: "audio/wav" });
}

export function CheckinVoz({
  revisar,
  aoAlternarManual,
}: {
  revisar: (dados: ExtracaoVoz) => void;
  aoAlternarManual?: () => void;
}) {
  const atual = useRef<Gravacao | null>(null);
  const reenvioRef = useRef<AbortController | null>(null);
  const audioPendente = useRef<Blob | null>(null);
  const [temAudioSalvo, setTemAudioSalvo] = useState(false);
  const [fase, setFase] = useState<"pronto" | "permissao" | "gravando" | "processando">("pronto");
  const [segundos, setSegundos] = useState(0);
  const [erro, setErro] = useState<unknown>();
  const [avisoCancelamento, setAvisoCancelamento] = useState("");
  const [saude, setSaude] = useState<EstadoSaude>();
  const [erroSaude, setErroSaude] = useState<unknown>();
  const [verificandoSaude, setVerificandoSaude] = useState(false);

  async function verificarServico(signal?: AbortSignal) {
    if (MODO !== "real") return;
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

  function limparAudioSalvo() {
    audioPendente.current = null;
    setTemAudioSalvo(false);
  }

  function cancelar() {
    reenvioRef.current?.abort();
    reenvioRef.current = null;
    const item = atual.current;
    atual.current = null;
    if (!item) return;
    item.cancelamento.abort();
    liberarMicrofone(item);
    item.partes.length = 0;
  }

  useEffect(() => {
    const controle = new AbortController();
    void verificarServico(controle.signal);
    return () => {
      controle.abort();
      cancelar();
      audioPendente.current = null;
    };
  }, []);

  async function enviarBlob(arquivo: Blob, signal: AbortSignal) {
    const corpo = new FormData();
    corpo.append("arquivo", arquivo, "checkin.wav");
    const resposta = await api<unknown>("/multimodal/checkin-audio/extrair", {
      method: "POST",
      body: corpo,
      signal,
    });
    const r = resposta as Partial<ExtracaoVoz> | null;
    if (!r || typeof r !== "object" || typeof r.transcricao !== "string" || !Array.isArray(r.campos_faltantes)) {
      throw new ApiError(200, "A API retornou uma resposta inválida na extração de voz. Tente novamente.", {
        codigo: "RESPOSTA_INVALIDA",
        categoria: "resposta_invalida",
        recuperavel: true,
      });
    }
    return resposta as ExtracaoVoz;
  }

  async function reenviarGravacao() {
    const arquivo = audioPendente.current;
    if (!arquivo || fase !== "pronto") return;
    const controle = new AbortController();
    reenvioRef.current = controle;
    setErro(undefined);
    setAvisoCancelamento("");
    setFase("processando");
    try {
      const dados = await enviarBlob(arquivo, controle.signal);
      if (!controle.signal.aborted) {
        limparAudioSalvo();
        revisar(dados);
      }
    } catch (falha) {
      if (controle.signal.aborted || ehCancelamento(falha)) {
        setAvisoCancelamento("Transcrição cancelada.");
        return;
      }
      setErro(falha);
    } finally {
      if (reenvioRef.current === controle) {
        reenvioRef.current = null;
        setFase("pronto");
      }
    }
  }

  async function enviar(item: Gravacao) {
    if (atual.current !== item || !item.processador || !item.contexto) return;
    const taxa = item.contexto.sampleRate;
    liberarMicrofone(item);
    setFase("processando");
    try {
      if (!item.amostras) {
        setErro("A gravação está vazia. Tente gravar novamente ou preencha manualmente.");
        return;
      }
      const arquivo = wav(item, taxa);
      item.partes.length = 0;
      audioPendente.current = arquivo;
      setTemAudioSalvo(true);
      const dados = await enviarBlob(arquivo, item.cancelamento.signal);
      if (atual.current === item) {
        limparAudioSalvo();
        revisar(dados);
      }
    } catch (falha) {
      if (atual.current !== item || item.cancelamento.signal.aborted || ehCancelamento(falha)) {
        setAvisoCancelamento("Transcrição cancelada.");
        return;
      }
      if (falha instanceof ApiError && !falha.recuperavel) {
        limparAudioSalvo();
      }
      setErro(falha);
    } finally {
      if (atual.current === item) {
        atual.current = null;
        setFase("pronto");
      }
    }
  }

  async function iniciar() {
    if (atual.current || reenvioRef.current) return;
    setErro(undefined);
    setAvisoCancelamento("");
    limparAudioSalvo();
    setSegundos(0);
    if (!navigator.mediaDevices?.getUserMedia || typeof AudioWorkletNode === "undefined" || typeof AudioContext === "undefined") {
      setErro("Este navegador não oferece gravação neste endereço. Use HTTPS ou localhost, ou preencha manualmente.");
      return;
    }
    const item: Gravacao = { cancelamento: new AbortController(), partes: [], amostras: 0 };
    atual.current = item;
    setFase("permissao");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } });
      item.stream = stream;
      if (atual.current !== item) return liberarMicrofone(item);
      const contexto = new AudioContext({ sampleRate: 16000 });
      item.contexto = contexto;
      await contexto.audioWorklet.addModule("/checkin-pcm.js");
      await contexto.resume();
      if (atual.current !== item) return liberarMicrofone(item);
      const processador = new AudioWorkletNode(contexto, "checkin-pcm", { numberOfOutputs: 0 });
      item.processador = processador;
      const maximo = Math.min(contexto.sampleRate * 600, Math.floor((10 * 1024 * 1024 - 44) / 2));
      processador.port.onmessage = ({ data }: MessageEvent<Float32Array>) => {
        if (atual.current !== item) return;
        const parte = data.subarray(0, maximo - item.amostras);
        item.partes.push(parte);
        item.amostras += parte.length;
        setSegundos(Math.floor(item.amostras / contexto.sampleRate));
        if (item.amostras === maximo) void enviar(item);
      };
      function falhaGravacao() {
        if (atual.current !== item || !item.processador) return;
        cancelar();
        setFase("pronto");
        setErro("A gravação foi interrompida pelo dispositivo. Tente novamente ou preencha manualmente.");
      }
      processador.onprocessorerror = falhaGravacao;
      stream.getTracks().forEach((faixa) => faixa.addEventListener("ended", falhaGravacao, { once: true }));
      contexto.createMediaStreamSource(stream).connect(processador);
      setFase("gravando");
    } catch (falha) {
      if (atual.current !== item) return liberarMicrofone(item);
      cancelar();
      setFase("pronto");
      const nome = falha instanceof DOMException ? falha.name : "";
      setErro(nome === "NotAllowedError" ? "A permissão para usar o microfone foi negada."
        : nome === "NotFoundError" || nome === "NotReadableError" ? "O microfone está indisponível."
        : "Não foi possível iniciar a gravação.");
    }
  }

  const modeloIndisponivel = MODO === "real" && saude && saude.ollama !== "ok" && saude.ollama !== "mock";

  return (
    <section className="checkin__cartao" aria-labelledby="titulo-voz">
      <h2 id="titulo-voz">Check-in por voz</h2>
      <p>Diga sua energia e seu estresse de 1 a 5 e quantas horas dormiu.</p>

      {erroSaude !== undefined && erro === undefined && (
        <AvisoErro
          titulo="API indisponível para transcrição por voz"
          erro={erroSaude}
          mensagem="Não foi possível verificar o serviço de voz."
          tentarNovamente={() => { void verificarServico(); }}
          rotuloTentativa={verificandoSaude ? "Verificando…" : "Verificar conexão"}
          desabilitarTentativa={verificandoSaude || fase !== "pronto"}
          acoes={aoAlternarManual ? (
            <button type="button" className="botao" onClick={aoAlternarManual}>
              Preencher manualmente
            </button>
          ) : undefined}
        />
      )}

      {modeloIndisponivel && erro === undefined && (
        <div className="aviso-servico" role="status">
          <strong>Serviço de modelos (Ollama) indisponível</strong>
          <p className="texto-menor">
            A transcrição e a extração automática das escalas dependem do modelo local no servidor. Recomendamos usar o preenchimento manual enquanto o modelo estiver fora do ar.
          </p>
          <div className="acoes">
            <button
              type="button"
              className="botao"
              disabled={verificandoSaude || fase !== "pronto"}
              onClick={() => { void verificarServico(); }}
            >
              {verificandoSaude ? "Verificando…" : "Verificar novamente"}
            </button>
            {aoAlternarManual && (
              <button type="button" className="botao" onClick={aoAlternarManual}>
                Preencher manualmente
              </button>
            )}
          </div>
        </div>
      )}

      {fase === "gravando" && <p><span role="status">Gravando</span> · {segundos} s</p>}
      {fase === "permissao" && <p role="status">Aguardando acesso ao microfone…</p>}
      {fase === "processando" && <p role="status">Transcrevendo e extraindo suas respostas…</p>}
      {avisoCancelamento && <p className="secundario" role="status">{avisoCancelamento}</p>}

      {erro !== undefined && (
        <AvisoErro
          erro={erro}
          mensagem="Não foi possível extrair os dados do áudio."
          tentarNovamente={temAudioSalvo && fase === "pronto" ? () => { void reenviarGravacao(); } : undefined}
          rotuloTentativa="Tentar enviar gravação novamente"
          acoes={aoAlternarManual ? (
            <button type="button" className="botao" onClick={aoAlternarManual}>
              Preencher manualmente
            </button>
          ) : undefined}
        />
      )}

      <div className="acoes">
        {fase === "pronto" && (
          <button className="botao botao--principal" type="button" onClick={iniciar}>
            {temAudioSalvo ? "Gravar novo áudio" : "Iniciar gravação"}
          </button>
        )}
        {fase === "gravando" && (
          <button className="botao botao--principal" type="button" onClick={() => {
            if (atual.current) void enviar(atual.current);
          }}>Finalizar e transcrever</button>
        )}
        {fase !== "pronto" && (
          <button className="botao" type="button" onClick={() => {
            const emProcessamento = fase === "processando";
            cancelar();
            setFase("pronto");
            setErro(undefined);
            setAvisoCancelamento(emProcessamento ? "Transcrição cancelada." : "Gravação cancelada.");
          }}>Cancelar</button>
        )}
      </div>
    </section>
  );
}
