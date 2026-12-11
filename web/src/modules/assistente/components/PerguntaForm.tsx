"use client";

import { useEffect, useState, type Ref } from "react";

import { BotaoVoz } from "./BotaoVoz";

const MAXIMO = 1000;
const MINIMO = 3; // o mesmo mínimo de PerguntaIn (schemas.py:12)

type Props = {
  campo: Ref<HTMLTextAreaElement>;
  texto: string;
  aoEditar: (texto: string) => void;
  carregando: boolean;
  aoEnviar: (pergunta: string) => void;
  aoCancelar: () => void;
};

export function PerguntaForm({ campo, texto, aoEditar, carregando, aoEnviar, aoCancelar }: Props) {
  const [invalida, setInvalida] = useState(false);
  const [segundos, setSegundos] = useState(0);

  // Cronômetro só enquanto espera: a latência local pode chegar a minutos.
  useEffect(() => {
    if (!carregando) {
      setSegundos(0);
      return;
    }
    const inicio = performance.now();
    const id = window.setInterval(() => setSegundos((performance.now() - inicio) / 1000), 100);
    return () => window.clearInterval(id);
  }, [carregando]);

  // A fala entra no campo, depois do que já estava digitado, e só vai embora quando o estudante enviar.
  function receberFala(fala: string) {
    const junto = [texto.trim(), fala.trim()].filter(Boolean).join(" ");
    aoEditar(junto.slice(0, MAXIMO));
    return junto.length <= MAXIMO;
  }

  const mostrarErro = invalida && texto.trim().length < MINIMO;

  function enviar() {
    const pergunta = texto.trim();
    if (carregando) return;
    if (pergunta.length < MINIMO) {
      setInvalida(true);
      return;
    }
    setInvalida(false);
    aoEnviar(pergunta);
  }

  function aoTeclar(evento: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (evento.key !== "Enter") return;
    if (evento.nativeEvent.isComposing) return; // Enter de IME fecha a composição; não é envio
    if (evento.shiftKey && !evento.metaKey && !evento.ctrlKey) return; // Shift+Enter quebra a linha
    evento.preventDefault();
    enviar();
  }

  return (
    <form
      className="pergunta"
      onSubmit={(evento) => {
        evento.preventDefault();
        enviar();
      }}
    >
      <div className="pergunta__topo">
        <label className="pergunta__rotulo" htmlFor="pergunta">
          Sua pergunta
        </label>
        <span className="pergunta__contador secundario" id="contador-pergunta">
          {texto.length}/{MAXIMO}
        </span>
      </div>

      <textarea
        id="pergunta"
        className="pergunta__campo"
        value={texto}
        ref={campo}
        onChange={(evento) => aoEditar(evento.target.value)}
        onKeyDown={aoTeclar}
        maxLength={MAXIMO}
        rows={2}
        aria-invalid={mostrarErro || undefined}
        aria-describedby={mostrarErro ? "contador-pergunta dica-pergunta erro-pergunta" : "contador-pergunta dica-pergunta"}
        placeholder="Ex.: trabalho 8 horas por dia e tenho 2 horas livres à noite. Como encaixo o estudo?"
      />
      {mostrarErro && <p className="falha" id="erro-pergunta" role="alert">Digite pelo menos 3 caracteres.</p>}

      <BotaoVoz desabilitado={carregando} aoTranscrever={receberFala} />

      <div className="pergunta__acoes">
        <p className="pergunta__dica texto-menor secundario" id="dica-pergunta">
          Enter envia · Shift+Enter quebra a linha
        </p>
        <div className="pergunta__botoes">
          {carregando && (
            <span className="pergunta__tempo texto-menor secundario">
              {segundos.toFixed(1).replace(".", ",")} s
            </span>
          )}
          {/* As `key` impedem o React de reaproveitar o botão: virando submit no meio do clique, "Cancelar" reenviava. */}
          {carregando ? (
            <button key="cancelar" type="button" className="botao botao--secundario" onClick={aoCancelar}>
              Cancelar
            </button>
          ) : (
            <button key="perguntar" type="submit" className="botao botao--principal" disabled={!texto.trim()}>
              Perguntar
            </button>
          )}
        </div>
      </div>
    </form>
  );
}
