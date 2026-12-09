"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import type { BlocoPlano, TurnoIn, TurnoOut } from "@/lib/contrato-jornada";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { FonteModal } from "@/modules/jornada/FonteModal";
import { novoIdentificador, enviarTurno } from "@/modules/jornada/service";
import { mensagemErro } from "@/modules/jornada/useLeitura";
import { Markdown } from "@/modules/plano/Markdown";

import { Pendencias } from "./Pendencias";

export function Assistente({ blocos, selecionado, selecionar, semana, checkin, previa }: {
  blocos: BlocoPlano[]; selecionado?: BlocoPlano; selecionar: (bloco: BlocoPlano | undefined) => void;
  semana: string; checkin: () => void; previa: () => void;
}) {
  const router = useRouter();
  const { definirPropostaMentor } = useFluxo();
  const atalhos = useRef<HTMLDetailsElement>(null);
  const [ultimo, setUltimo] = useState<TurnoOut>();
  const [texto, setTexto] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState("");
  const [fonte, setFonte] = useState<string>();
  const campo = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    function fecharFora(evento: PointerEvent) {
      if (atalhos.current && evento.target instanceof Node && !atalhos.current.contains(evento.target)) {
        atalhos.current.open = false;
      }
    }
    document.addEventListener("pointerdown", fecharFora);
    return () => document.removeEventListener("pointerdown", fecharFora);
  }, []);

  async function enviar(acao: TurnoIn["acao"], intencao: "fonte" | "texto" = "texto") {
    if (enviando || (intencao === "fonte" && !selecionado)) return;
    setEnviando(true);
    setErro("");
    try {
      const resultado = await enviarTurno({
        client_turn_id: novoIdentificador(),
        conversa_id: ultimo?.conversa_id,
        tier_autorizado: 0,
        acao,
        texto: acao === "mensagem" ? intencao === "fonte" ? "Ver fonte do bloco" : texto.trim() : undefined,
        bloco_ocorrencia_id: acao !== "recalcular" ? selecionado?.bloco_ocorrencia_id : undefined,
        semana_inicio: acao === "recalcular" ? semana : undefined,
      });
      setUltimo(resultado);
      if (resultado.tipo === "resposta" && intencao === "fonte") {
        const referencia = resultado.fontes.find((item) => item.tipo === "material_pagina") ?? resultado.fontes[0];
        if (referencia) setFonte(referencia.fonte_id);
      }
      if (acao === "mensagem" && intencao === "texto" && resultado.tipo !== "precisa_entrada") setTexto("");
    } catch (erro) {
      setErro(mensagemErro(erro));
    } finally {
      setEnviando(false);
    }
  }

  function mensagem(evento: FormEvent) {
    evento.preventDefault();
    void enviar("mensagem");
  }

  return (
    <section className="cartao assistente-bancada sem-impressao" aria-labelledby="titulo-assistente">
      <h2 id="titulo-assistente">Assistente</h2>
      <p className="secundario texto-menor">Planeje a semana, veja fontes do plano ou peça uma tática de estudo. As respostas usam orientações predefinidas.</p>
      {blocos.length > 0 && (
        <label className="campo__etiqueta">Bloco de estudo
          <select className="entrada" value={selecionado?.bloco_ocorrencia_id ?? ""} disabled={enviando}
            onChange={(e) => selecionar(blocos.find((bloco) => bloco.bloco_ocorrencia_id === e.target.value))}>
            <option value="">Selecionar bloco</option>
            {blocos.map((bloco) => <option key={bloco.bloco_ocorrencia_id} value={bloco.bloco_ocorrencia_id}>
              {bloco.disciplina} · {bloco.dia.slice(8)}/{bloco.dia.slice(5, 7)} · {bloco.inicio.slice(0, 5)}
            </option>)}
          </select>
        </label>
      )}
      <div className="acoes">
        <button type="button" className="botao" disabled={!selecionado || enviando}
          onClick={() => void enviar("mensagem", "fonte")}>Ver fonte do bloco</button>
        <button type="button" className="botao" disabled={enviando} onClick={() => void enviar("pedir_tatica")}>Pedir tática</button>
        <button type="button" className="botao" disabled={enviando} onClick={() => void enviar("recalcular")}>Recalcular plano</button>
      </div>
      {enviando && <p role="status" className="secundario">Consultando o assistente.</p>}
      {erro && <p role="alert" className="falha">{erro}</p>}
      {ultimo && (
        <div className="retorno-assistente" aria-live="polite">
          {ultimo.tipo === "resposta" && <Markdown texto={ultimo.mensagem.markdown} />}
          {ultimo.tipo === "recusa" && <p className="aviso aviso--recusa">{ultimo.veredito.resposta_bloqueio ?? "O assistente não pode atender a este pedido."}</p>}
          {ultimo.tipo === "precisa_entrada" && (
            <>
              <Pendencias itens={ultimo.pendencias} checkin={checkin} previa={previa} />
              {ultimo.pendencias.some(({ codigo }) => codigo === "TEXTO") && (
                <button className="botao-texto" type="button" onClick={() => campo.current?.focus()}>Escrever mensagem</button>
              )}
            </>
          )}
          {ultimo.tipo === "proposta" && (
            <>
              <Markdown texto={ultimo.previa.mensagem.markdown} />
              <button type="button" className="botao botao--principal" onClick={() => {
                definirPropostaMentor(ultimo.previa);
                router.push("/plano");
              }}>Revisar prévia</button>
            </>
          )}
          {ultimo.fontes.length > 0 && (
            <ul className="lista-simples">
              {ultimo.fontes.map((item) => (
                <li key={item.fonte_id}><button type="button" className="botao-texto" onClick={() => setFonte(item.fonte_id)}>
                  {item.titulo}{item.pagina !== null && ` · p. ${item.pagina}`}
                </button></li>
              ))}
            </ul>
          )}
        </div>
      )}
      <form className="formulario" onSubmit={mensagem}>
        <label className="campo__etiqueta">Mensagem sobre seus estudos
          <textarea ref={campo} className="entrada" value={texto} rows={2} maxLength={4000}
            onChange={(e) => setTexto(e.target.value)} placeholder="Preciso organizar minha revisão" />
        </label>
        <div className="titulo-acoes">
          <details ref={atalhos} className="atalhos-assistente" onKeyDown={(evento) => {
            if (evento.key !== "Escape" || !atalhos.current?.open) return;
            atalhos.current.open = false;
            atalhos.current.querySelector("summary")?.focus();
          }}>
            <summary className="botao" aria-label="Adicionar material ou compromisso">+</summary>
            <ul>
              <li><Link href="/materiais">Meus materiais</Link></li>
              <li><Link href="/upload">Enviar PDF ou imagem</Link></li>
              <li><Link href="/compromissos">Compromissos fixos</Link></li>
            </ul>
          </details>
          <button className="botao botao--principal" disabled={enviando || !texto.trim()}>Enviar</button>
        </div>
      </form>
      {fonte && <FonteModal id={fonte} fechar={() => setFonte(undefined)} />}
    </section>
  );
}
