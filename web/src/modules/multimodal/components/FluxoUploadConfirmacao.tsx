"use client";

import { useEffect, useRef, useState } from "react";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { confirmarExtracao } from "../service";
import type { JanelaExtraida, Material, ResultadoExtracao } from "../types";
import { RevisaoExtracao } from "./RevisaoExtracao";
import { UploadCard } from "./UploadCard";
import "../multimodal.css";

export function FluxoUploadConfirmacao({
  aoSalvar,
  aoAbrirManual,
}: {
  aoSalvar: (materiais: Material[]) => void;
  aoAbrirManual?: () => void;
}) {
  const [resultado, setResultado] = useState<ResultadoExtracao>();
  const [confirmando, setConfirmando] = useState(false);
  const [mensagem, setMensagem] = useState("");
  const [erro, setErro] = useState<unknown>();
  const emAndamento = useRef(false);
  const titulo = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (resultado) titulo.current?.focus();
  }, [resultado]);

  async function confirmar(materiais: Material[], janelas: JanelaExtraida[]) {
    if (!resultado || emAndamento.current) return;
    emAndamento.current = true;
    setConfirmando(true);
    setErro(undefined);
    try {
      const salvo = await confirmarExtracao(resultado.documento, materiais, janelas);
      setResultado(undefined);
      setMensagem(`Envio confirmado. Materiais: ${salvo.materiais_salvos}. Prazos: ${salvo.prazos_salvos}. Compromissos: ${salvo.compromissos_salvos}.`);
      aoSalvar(salvo.materiais);
    } catch (falha) {
      setErro(falha);
    } finally {
      emAndamento.current = false;
      setConfirmando(false);
    }
  }

  return (
    <section id="enviar" className="sb-shell acervo__upload" aria-labelledby="titulo-envio">
      <h2 id="titulo-envio" ref={titulo} tabIndex={-1}>{resultado ? "Revise o que foi extraído" : "Enviar documento"}</h2>
      {mensagem && <p className="sb-alert" role="status">{mensagem}</p>}
      {erro !== undefined && (
        <AvisoErro
          titulo="Não foi possível confirmar o envio — a revisão continua preservada abaixo"
          erro={erro}
          mensagem="Não foi possível confirmar o envio agora. A revisão continua disponível para tentar novamente."
        />
      )}
      {resultado ? (
        <fieldset className="acervo__revisao" disabled={confirmando} aria-busy={confirmando}>
          <legend className="sr-only">Revisão dos itens extraídos</legend>
          {confirmando && <p role="status">Confirmando e indexando o documento…</p>}
          <RevisaoExtracao resultado={resultado} onConfirmarParaAcervo={confirmar} onVoltarUpload={() => {
            setResultado(undefined);
            setErro(undefined);
            setMensagem("Extração descartada.");
          }} />
        </fieldset>
      ) : (
        <UploadCard
          aoAbrirManual={aoAbrirManual}
          onExtraido={(dados) => {
            setMensagem("");
            setErro(undefined);
            setResultado(dados);
          }}
        />
      )}
    </section>
  );
}
