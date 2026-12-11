"use client";

import { useEffect, useRef, useState } from "react";

import { ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { BloqueioError } from "@/lib/veredito";
import { wav } from "@/lib/wav";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { EstadoBloqueio, causaDoBloqueio } from "@/modules/fluxo/components/EstadoBloqueio";

import { transcreverFala } from "../service";

const MAXIMO_S = 60; // uma fala dessas enche quase todo o campo de texto

type Gravacao = {
  controle: AbortController;
  partes: Float32Array[];
  amostras: number;
  stream?: MediaStream;
  contexto?: AudioContext;
};

function soltarMicrofone(item: Gravacao) {
  item.stream?.getTracks().forEach((faixa) => faixa.stop());
  if (item.contexto && item.contexto.state !== "closed") void item.contexto.close().catch(() => {});
}

type Props = {
  desabilitado: boolean;
  /** Recebe o texto falado; devolve `false` se ele não coube inteiro no campo. */
  aoTranscrever: (fala: string) => boolean;
};

/** Microfone do chat: vale para a pergunta de estudo e para o pedido de plano. */
export function BotaoVoz({ desabilitado, aoTranscrever }: Props) {
  const atual = useRef<Gravacao | null>(null);
  const [fase, setFase] = useState<"pronto" | "gravando" | "transcrevendo">("pronto");
  const [segundos, setSegundos] = useState(0);
  const [aviso, setAviso] = useState("");
  const [erro, setErro] = useState<unknown>();
  const [bloqueio, setBloqueio] = useState<BloqueioError>();

  function cancelar() {
    const item = atual.current;
    atual.current = null;
    if (!item) return;
    item.controle.abort();
    soltarMicrofone(item);
    setFase("pronto");
  }

  // O texto pode mudar enquanto a fala é gravada ou transcrita: vale sempre a função da última renderização.
  const receber = useRef(aoTranscrever);
  useEffect(() => { receber.current = aoTranscrever; }, [aoTranscrever]);

  useEffect(() => cancelar, []);

  async function finalizar(item: Gravacao) {
    if (atual.current !== item) return;
    const taxa = item.contexto?.sampleRate ?? 16000;
    soltarMicrofone(item);
    setFase("transcrevendo");
    try {
      if (!item.amostras && MODO !== "mock") throw "A gravação está vazia. Tente de novo ou digite a mensagem.";
      const fala = await transcreverFala(wav(item, taxa), item.controle.signal);
      if (atual.current !== item) return;
      setAviso(receber.current(fala)
        ? "Confira o texto antes de enviar."
        : "A fala passou do limite do campo e foi cortada. Confira antes de enviar.");
    } catch (falha) {
      if (atual.current !== item || ehCancelamento(falha)) return;
      if (falha instanceof BloqueioError) setBloqueio(falha);
      else setErro(falha);
    } finally {
      if (atual.current === item) {
        atual.current = null;
        setFase("pronto");
      }
    }
  }

  async function iniciar() {
    if (atual.current) return;
    setAviso("");
    setErro(undefined);
    setBloqueio(undefined);
    setSegundos(0);
    const item: Gravacao = { controle: new AbortController(), partes: [], amostras: 0 };
    atual.current = item;
    if (MODO === "mock") return void finalizar(item);

    if (typeof navigator.mediaDevices?.getUserMedia !== "function" || typeof AudioWorkletNode === "undefined") {
      atual.current = null;
      setErro("Este navegador não grava áudio neste endereço. Use HTTPS ou localhost, ou digite a mensagem.");
      return;
    }
    try {
      item.stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } });
      if (atual.current !== item) return soltarMicrofone(item);
      const contexto = new AudioContext({ sampleRate: 16000 });
      item.contexto = contexto;
      await contexto.audioWorklet.addModule("/checkin-pcm.js");
      await contexto.resume();
      if (atual.current !== item) return soltarMicrofone(item);
      const processador = new AudioWorkletNode(contexto, "checkin-pcm", { numberOfOutputs: 0 });
      const maximo = contexto.sampleRate * MAXIMO_S;
      processador.port.onmessage = ({ data }: MessageEvent<Float32Array>) => {
        if (atual.current !== item || item.amostras >= maximo) return;
        const parte = data.subarray(0, maximo - item.amostras);
        item.partes.push(parte);
        item.amostras += parte.length;
        setSegundos(Math.floor(item.amostras / contexto.sampleRate));
        if (item.amostras >= maximo) void finalizar(item);
      };
      contexto.createMediaStreamSource(item.stream).connect(processador);
      setFase("gravando");
    } catch (falha) {
      if (atual.current !== item) return soltarMicrofone(item);
      cancelar();
      setErro(falha instanceof DOMException && falha.name === "NotAllowedError"
        ? "A permissão para usar o microfone foi negada."
        : "Não foi possível usar o microfone.");
    }
  }

  return (
    <div className="pergunta__voz">
      <div className="acoes">
        {fase === "pronto" && (
          <button type="button" className="botao" disabled={desabilitado} onClick={() => { void iniciar(); }}>
            Falar
          </button>
        )}
        {fase === "gravando" && (
          <button type="button" className="botao" onClick={() => { if (atual.current) void finalizar(atual.current); }}>
            Concluir fala
          </button>
        )}
        {fase !== "pronto" && <button type="button" className="botao" onClick={cancelar}>Cancelar fala</button>}
        <span className="texto-menor secundario" role="status">
          {fase === "gravando" ? `Gravando · ${segundos} de ${MAXIMO_S} s` : fase === "transcrevendo" ? "Transcrevendo…" : aviso}
        </span>
      </div>
      {bloqueio && <EstadoBloqueio frase={bloqueio.mensagem} causa={causaDoBloqueio(bloqueio.categoria, "pedido")} />}
      {erro !== undefined && <AvisoErro erro={erro} mensagem="Não foi possível transcrever o áudio. Digite a mensagem." />}
    </div>
  );
}
