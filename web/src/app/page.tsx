"use client";

import { useEffect, useRef, useState } from "react";

import { ApiError, consultarSaude, ehCancelamento, type EstadoSaude } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { PerguntaForm } from "@/modules/assistente/components/PerguntaForm";
import { PipelineToggle } from "@/modules/assistente/components/PipelineToggle";
import { RespostaCard } from "@/modules/assistente/components/RespostaCard";
import { abrirConversa, obterInfo, perguntar, retomarConversa } from "@/modules/assistente/service";
import type { Pipeline, Resposta } from "@/modules/assistente/types";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import "@/modules/assistente/assistente.css";

const exemplos = [
  "Como organizar minhas sessões de estudo nesta semana?",
  "Quais tópicos aparecem nos materiais que enviei?",
  "Como revisar um conteúdo sem apenas reler as anotações?",
];

type Turno = {
  id: number;
  pergunta: string;
  pipeline: Pipeline;
} & (
  | { estado: "esperando" | "cancelado" }
  | { estado: "pronto"; resposta: Resposta }
  | { estado: "erro"; erro: unknown; mensagemPadrao: string; podeRepetir: boolean }
);

function mensagemPadraoAssistente(erro: unknown) {
  if (erro instanceof ApiError) {
    if (erro.status === 503) return "O modelo ou a busca de materiais está indisponível. Tente novamente em instantes.";
    if (erro.status === 504) return "O modelo demorou mais do que o esperado. Tente novamente.";
    if (erro.status === 422) return "Revise a pergunta. Use entre 3 e 1.000 caracteres.";
  }
  return "Não foi possível obter uma resposta válida do assistente. Tente novamente.";
}

export default function Home() {
  const [pipeline, setPipeline] = useState<Pipeline>("classico");
  const [turnos, setTurnos] = useState<Turno[]>([]);
  const [rascunho, setRascunho] = useState("");
  const [saude, setSaude] = useState<EstadoSaude>();
  const [erroConexao, setErroConexao] = useState<unknown>();
  const [verificandoConexao, setVerificandoConexao] = useState(false);
  const escolheuModo = useRef(false);
  const ativo = useRef<{ controle: AbortController; id: number; pergunta: string } | undefined>(undefined);
  const proximoId = useRef(0);
  const sessaoId = useRef<string | undefined>(undefined);
  const [restaurados, setRestaurados] = useState(0); // turnos anteriores não puxam o foco ao abrir a página
  const campo = useRef<HTMLTextAreaElement>(null);
  const ultimo = useRef<HTMLLIElement>(null);
  const atual = turnos.at(-1);
  const carregando = atual?.estado === "esperando";

  async function verificarAssistente(signal?: AbortSignal) {
    setVerificandoConexao(true);
    try {
      const [infoResultado, saudeResultado] = await Promise.allSettled([
        obterInfo(signal),
        MODO === "real" ? consultarSaude(signal) : Promise.resolve<EstadoSaude>({ status: "mock", ollama: "mock", indice: { existe: true } }),
      ]);
      if (signal?.aborted) return;

      if (infoResultado.status === "fulfilled") {
        const info = infoResultado.value;
        if (!escolheuModo.current && (info?.pipeline === "classico" || info?.pipeline === "agentes")) {
          setPipeline(info.pipeline);
        }
        setErroConexao(undefined);
      } else if (!ehCancelamento(infoResultado.reason)) {
        setErroConexao(infoResultado.reason);
      }

      if (saudeResultado.status === "fulfilled") {
        setSaude(saudeResultado.value);
        if (infoResultado.status === "fulfilled") setErroConexao(undefined);
      } else if (!ehCancelamento(saudeResultado.reason) && infoResultado.status !== "fulfilled") {
        setSaude(undefined);
        setErroConexao(saudeResultado.reason);
      }
    } finally {
      if (!signal?.aborted) setVerificandoConexao(false);
    }
  }

  useEffect(() => {
    const controle = new AbortController();
    void verificarAssistente(controle.signal);
    if (MODO === "real") {
      retomarConversa(controle.signal).then((conversa) => {
        // Quem perguntou antes de o histórico chegar já está numa sessão nova
        if (controle.signal.aborted || ativo.current || proximoId.current > 0) return;
        sessaoId.current = conversa.sessao_id;
        proximoId.current = conversa.turnos.length;
        setRestaurados(conversa.turnos.length);
        setTurnos(conversa.turnos.map(({ pergunta, resposta }, i) => (
          { id: i + 1, pergunta, pipeline: resposta.pipeline, estado: "pronto", resposta })));
      }).catch(() => {
        // Sem histórico a página ainda funciona: a próxima pergunta abre uma conversa.
      });
    }
    return () => {
      controle.abort();
      ativo.current?.controle.abort();
    };
  }, []);

  useEffect(() => {
    if (atual?.estado === "esperando") ultimo.current?.scrollIntoView({ block: "nearest" });
  }, [atual]);

  function atualizar(turno: Turno) {
    setTurnos((lista) => lista.map((item) => item.id === turno.id ? turno : item));
  }

  function restaurarNoCampo(texto: string) {
    setRascunho(texto);
    campo.current?.focus();
  }

  async function enviar(pergunta: string, modo: Pipeline, repeticao?: number) {
    if (ativo.current) return;
    const id = repeticao ?? ++proximoId.current;
    const controle = new AbortController();
    ativo.current = { controle, id, pergunta };
    const entrada = { id, pergunta, pipeline: modo };
    const pendente: Turno = { ...entrada, estado: "esperando" };
    if (repeticao !== undefined) atualizar(pendente);
    else {
      setTurnos((lista) => [...lista, pendente]);
      setRascunho("");
    }
    try {
      const resposta = await perguntar(pergunta, modo, sessaoId.current, controle.signal);
      if (resposta.sessao_id) sessaoId.current = resposta.sessao_id;
      if (!controle.signal.aborted) {
        setErroConexao(undefined);
        atualizar({ ...entrada, estado: "pronto", resposta });
      }
    } catch (erro) {
      if (controle.signal.aborted || ehCancelamento(erro)) return;
      atualizar({
        ...entrada,
        estado: "erro",
        erro,
        mensagemPadrao: mensagemPadraoAssistente(erro),
        podeRepetir: !(erro instanceof ApiError && erro.status === 422),
      });
    } finally {
      if (ativo.current?.controle === controle) ativo.current = undefined;
    }
  }

  async function novaConversa() {
    if (ativo.current) return;
    sessaoId.current = undefined; // se a chamada falhar, a próxima pergunta abre a sessão
    setTurnos([]);
    setRestaurados(0);
    campo.current?.focus();
    if (MODO !== "real") return;
    try {
      const nova = await abrirConversa();
      sessaoId.current ??= nova;
    } catch {
      // Ver acima.
    }
  }

  function cancelar() {
    if (!atual || atual.id !== ativo.current?.id) return;
    const textoPergunta = ativo.current.pergunta;
    ativo.current.controle.abort();
    ativo.current = undefined;
    atualizar({ ...atual, estado: "cancelado" });
    setRascunho((atualTexto) => atualTexto.trim() ? atualTexto : textoPergunta);
    campo.current?.focus();
  }

  const modeloIndisponivel = MODO === "real" && erroConexao === undefined && saude && saude.ollama !== "ok" && saude.ollama !== "mock";
  const indiceIndisponivel = MODO === "real" && erroConexao === undefined && saude && saude.ollama === "ok" && !saude.indice?.existe;

  return (
    <main className="pagina conversa">
      <header className="conversa__cabecalho">
        <h1>Assistente de estudos</h1>
        {!!atual && (
          <button type="button" className="botao" disabled={carregando} onClick={() => { void novaConversa(); }}>
            Nova conversa
          </button>
        )}
      </header>

      {erroConexao !== undefined && (
        <AvisoErro
          titulo="Assistente indisponível no momento"
          erro={erroConexao}
          mensagem="Não foi possível conectar ao assistente. Confira se a API está em execução e tente novamente."
          tentarNovamente={() => { void verificarAssistente(); }}
          rotuloTentativa={verificandoConexao ? "Verificando…" : "Verificar conexão"}
          desabilitarTentativa={verificandoConexao || carregando}
        />
      )}

      {modeloIndisponivel && (
        <div className="aviso-servico" role="status">
          <strong>Serviço de modelos (Ollama) indisponível</strong>
          <p className="texto-menor">
            A API está ativa, mas o modelo de linguagem local não está respondendo. Perguntas que exigem geração ou embeddings podem falhar até o serviço voltar.
          </p>
          <div className="acoes">
            <button
              type="button"
              className="botao"
              disabled={verificandoConexao || carregando}
              onClick={() => { void verificarAssistente(); }}
            >
              {verificandoConexao ? "Verificando…" : "Verificar novamente"}
            </button>
          </div>
        </div>
      )}

      {indiceIndisponivel && (
        <div className="aviso-servico" role="status">
          <strong>Base científica ainda não indexada</strong>
          <p className="texto-menor">
            O índice vetorial de artigos científicos ainda não foi publicado neste banco. Consultas à literatura podem ficar indisponíveis até a indexação.
          </p>
          <div className="acoes">
            <button
              type="button"
              className="botao"
              disabled={verificandoConexao || carregando}
              onClick={() => { void verificarAssistente(); }}
            >
              {verificandoConexao ? "Verificando…" : "Verificar novamente"}
            </button>
          </div>
        </div>
      )}

      {!atual && (
        <section className="conversa__inicio" aria-labelledby="conversa-inicio">
          <h2 id="conversa-inicio">O que você quer estudar?</h2>
          <ul>
            {exemplos.map((exemplo) => (
              <li key={exemplo}><button type="button" className="botao" onClick={() => {
                setRascunho(exemplo);
                campo.current?.focus();
              }}>{exemplo}</button></li>
            ))}
          </ul>
        </section>
      )}

      {!!atual && (
        <ol className="conversa__mensagens" aria-label="Conversa desta página">
          {turnos.map((turno) => {
            const recente = turno.id === atual.id;
            return (
              <li key={turno.id} ref={recente ? ultimo : undefined}>
                <div className="conversa__pergunta">
                  <strong>Você</strong>
                  <p>{turno.pergunta}</p>
                </div>
                {turno.estado === "pronto" && <RespostaCard resposta={turno.resposta} focar={recente && turno.id > restaurados} />}
                {turno.estado === "esperando" && <p className="conversa__retorno" role="status">Buscando uma resposta…</p>}
                {turno.estado === "erro" && (
                  <div className="conversa__retorno">
                    <AvisoErro
                      erro={turno.erro}
                      mensagem={turno.mensagemPadrao}
                      tentarNovamente={recente && turno.podeRepetir && !carregando
                        ? () => { void enviar(turno.pergunta, turno.pipeline, turno.id); }
                        : undefined}
                      acoes={!carregando ? (
                        <button type="button" className="botao" onClick={() => restaurarNoCampo(turno.pergunta)}>
                          Editar pergunta
                        </button>
                      ) : undefined}
                    />
                  </div>
                )}
                {turno.estado === "cancelado" && (
                  <div className="conversa__retorno acoes">
                    <p className="secundario" role="status">Envio cancelado.</p>
                    {!carregando && rascunho !== turno.pergunta && (
                      <button type="button" className="botao" onClick={() => restaurarNoCampo(turno.pergunta)}>
                        Restaurar pergunta
                      </button>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      )}

      <div className="conversa__compor">
        <PipelineToggle valor={pipeline} aoMudar={(novo) => {
          escolheuModo.current = true;
          setPipeline(novo);
        }} />
        <PerguntaForm campo={campo} texto={rascunho} aoEditar={setRascunho} carregando={carregando}
          aoEnviar={(pergunta) => { void enviar(pergunta, pipeline); }} aoCancelar={cancelar} />
      </div>
    </main>
  );
}
