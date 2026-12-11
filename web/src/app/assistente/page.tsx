"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { ApiError, consultarSaude, ehCancelamento, type EstadoSaude } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { BloqueioError } from "@/lib/veredito";
import { PerguntaForm } from "@/modules/assistente/components/PerguntaForm";
import { PipelineToggle } from "@/modules/assistente/components/PipelineToggle";
import { RespostaCard } from "@/modules/assistente/components/RespostaCard";
import { numerarCitacoes } from "@/modules/assistente/referencias";
import { abrirConversa, obterInfo, perguntar, retomarConversa } from "@/modules/assistente/service";
import type { Pipeline, Resposta } from "@/modules/assistente/types";
import { salvarCompromisso } from "@/modules/compromissos/service";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { EstadoBloqueio, causaDoBloqueio } from "@/modules/fluxo/components/EstadoBloqueio";
import { carregarPlano, podeConfirmarPlano } from "@/modules/fluxo/service";
import type { PlanoResposta } from "@/modules/fluxo/types";
import { FluxoUploadConfirmacao } from "@/modules/multimodal/components/FluxoUploadConfirmacao";
import { fontesCitadas } from "@/modules/plano/fontes";
import { Markdown } from "@/modules/plano/Markdown";
import { salvarPropostaPendente } from "@/modules/plano/propostaPendente";
import "@/modules/assistente/assistente.css";
import "@/modules/compromissos/compromissos.css";

const exemplos = [
  "Como organizar minhas sessões de estudo nesta semana?",
  "Quais tópicos aparecem nos materiais que enviei?",
  "Monte meu plano semanal priorizando as provas mais próximas.",
];

const DIAS_COMPROMISSO = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"];

// "Monte meu plano" pede um plano; "Como montar um cronograma?" é dúvida e vai para o assistente
const PADRAO_PEDIDO_PLANO =
  /^(?!\s*(?:como|o que|por que|porque|qual|quais|quando|quanto)\b)[\s\S]*\b(?:(?:mont|ger|cri|alter|ajust|reorganiz|recalcul|mud|atualiz)(?:ar?|e)|refazer|refaz|refaça)\b[\s\S]*\b(?:plano|grade|cronograma|semana|planejamento)\b/i;

type IntencaoChat = "pergunta" | "plano";

type Turno = {
  id: number;
  pergunta: string;
  pipeline: Pipeline;
  intencao: IntencaoChat;
} & (
  | { estado: "esperando" | "cancelado" }
  | { estado: "pronto"; resposta: Resposta }
  | { estado: "plano"; plano: PlanoResposta }
  | { estado: "bloqueado"; bloqueio: BloqueioError }
  | { estado: "sistema"; mensagem: string; acaoPlano?: string }
  | { estado: "erro"; erro: unknown; mensagemPadrao: string; podeRepetir: boolean }
);

function mensagemPadraoAssistente(erro: unknown) {
  if (erro instanceof ApiError) {
    if (erro.status === 503) return "O modelo ou a busca de materiais está indisponível. Tente novamente em instantes.";
    if (erro.status === 504) return "O modelo demorou mais do que o esperado. Tente novamente.";
    if (erro.status === 403) return "Consentimento LGPD revogado. Novas gerações de plano estão pausadas.";
    if (erro.status === 422) return "Revise a mensagem. Use entre 3 e 1.000 caracteres.";
  }
  return "Não foi possível obter uma resposta válida do assistente. Tente novamente.";
}

export default function AssistentePage() {
  const [pipeline, setPipeline] = useState<Pipeline>("classico");
  const [intencao, setIntencao] = useState<IntencaoChat>("pergunta");
  const [modoAlterarPlano, setModoAlterarPlano] = useState(false);
  const [turnos, setTurnos] = useState<Turno[]>([]);
  const [rascunho, setRascunho] = useState("");
  const [saude, setSaude] = useState<EstadoSaude>();
  const [erroConexao, setErroConexao] = useState<unknown>();
  const [verificandoConexao, setVerificandoConexao] = useState(false);

  const [menuMaisAberto, setMenuMaisAberto] = useState(false);
  const [dialogoAtivo, setDialogoAtivo] = useState<"material" | "compromisso" | null>(null);
  const [salvandoComp, setSalvandoComp] = useState(false);
  const [erroComp, setErroComp] = useState<unknown>();

  const escolheuModo = useRef(false);
  const ativo = useRef<{ controle: AbortController; id: number; pergunta: string } | undefined>(undefined);
  const proximoId = useRef(0);
  const sessaoId = useRef<string | undefined>(undefined);
  const [restaurados, setRestaurados] = useState(0); // turnos anteriores não puxam o foco ao abrir a página
  const campo = useRef<HTMLTextAreaElement>(null);
  const ultimo = useRef<HTMLLIElement>(null);
  const dialogoRef = useRef<HTMLDialogElement>(null);

  const atual = turnos.at(-1);
  const carregando = atual?.estado === "esperando";

  async function verificarAssistente(signal?: AbortSignal) {
    setVerificandoConexao(true);
    try {
      const [infoResultado, saudeResultado] = await Promise.allSettled([
        obterInfo(signal),
        MODO === "real"
          ? consultarSaude(signal)
          : Promise.resolve<EstadoSaude>({ status: "mock", ollama: "mock", indice: { existe: true } }),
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
    const params = new URLSearchParams(window.location.search);
    if (params.get("alterar") === "1") {
      setModoAlterarPlano(true);
      setIntencao("plano");
    }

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
          { id: i + 1, pergunta, pipeline: resposta.pipeline, intencao: "pergunta", estado: "pronto", resposta })));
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

  useEffect(() => {
    if (dialogoAtivo && dialogoRef.current && !dialogoRef.current.open) {
      dialogoRef.current.showModal();
    }
  }, [dialogoAtivo]);

  function atualizar(turno: Turno) {
    setTurnos((lista) => lista.map((item) => (item.id === turno.id ? turno : item)));
  }

  function restaurarNoCampo(texto: string) {
    setRascunho(texto);
    campo.current?.focus();
  }

  function adicionarNotaSistema(mensagem: string, acaoPlano?: string) {
    const id = ++proximoId.current;
    setTurnos((lista) => [
      ...lista,
      { id, pergunta: "", pipeline, intencao: "plano", estado: "sistema", mensagem, acaoPlano },
    ]);
  }

  async function enviar(
    pergunta: string,
    modo: Pipeline,
    repeticao?: number,
    intencaoForcada?: IntencaoChat,
  ) {
    if (ativo.current) return;
    const intencaoEfetiva: IntencaoChat =
      intencaoForcada ?? (intencao === "plano" || PADRAO_PEDIDO_PLANO.test(pergunta) ? "plano" : "pergunta");

    const id = repeticao ?? ++proximoId.current;
    const controle = new AbortController();
    ativo.current = { controle, id, pergunta };
    const entrada = { id, pergunta, pipeline: modo, intencao: intencaoEfetiva };
    const pendente: Turno = { ...entrada, estado: "esperando" };

    if (repeticao !== undefined) atualizar(pendente);
    else {
      setTurnos((lista) => [...lista, pendente]);
      setRascunho("");
    }

    try {
      if (intencaoEfetiva === "plano") {
        const plano = await carregarPlano(undefined, controle.signal, pergunta);
        if (!controle.signal.aborted) {
          setErroConexao(undefined);
          if (plano.proposta) {
            salvarPropostaPendente({ plano, origem: "assistente" });
          }
          atualizar({ ...entrada, estado: "plano", plano });
        }
      } else {
        const resposta = await perguntar(pergunta, modo, sessaoId.current, controle.signal);
        if (resposta.sessao_id) sessaoId.current = resposta.sessao_id;
        if (!controle.signal.aborted) {
          setErroConexao(undefined);
          atualizar({ ...entrada, estado: "pronto", resposta });
        }
      }
    } catch (erro) {
      if (controle.signal.aborted || ehCancelamento(erro)) return;
      if (erro instanceof BloqueioError) {
        atualizar({ ...entrada, estado: "bloqueado", bloqueio: erro });
        return;
      }
      atualizar({
        ...entrada,
        estado: "erro",
        erro,
        mensagemPadrao: mensagemPadraoAssistente(erro),
        podeRepetir: !(erro instanceof ApiError && (erro.status === 422 || erro.status === 403)),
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
    setRascunho((atualTexto) => (atualTexto.trim() ? atualTexto : textoPergunta));
    campo.current?.focus();
  }

  async function salvarCompromissoNoChat(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    if (salvandoComp) return;
    const campos = new FormData(evento.currentTarget);
    const titulo = String(campos.get("titulo") ?? "").trim();
    const diasSemana = campos.getAll("dia").map(Number);
    const inicio = String(campos.get("inicio") ?? "");
    const fim = String(campos.get("fim") ?? "");
    const horaCompleta = (h: string) => (h.length === 5 ? `${h}:00` : h);

    if (!titulo || diasSemana.length === 0) {
      setErroComp("Informe um título e selecione ao menos um dia da semana.");
      return;
    }
    if (!inicio || !fim || horaCompleta(inicio) >= horaCompleta(fim)) {
      setErroComp("O horário de início precisa ser anterior ao término.");
      return;
    }

    setSalvandoComp(true);
    setErroComp(undefined);
    try {
      const salvo = await salvarCompromisso({ titulo, dias_semana: diasSemana, inicio, fim });
      dialogoRef.current?.close();
      setDialogoAtivo(null);
      adicionarNotaSistema(
        `Compromisso fixo "${salvo.titulo}" (${salvo.inicio.slice(0, 5)}–${salvo.fim.slice(0, 5)}) adicionado à sua agenda.`,
        `Atualizar meu plano semanal considerando o novo compromisso "${salvo.titulo}".`,
      );
    } catch (falha) {
      setErroComp(falha);
    } finally {
      setSalvandoComp(false);
    }
  }

  const modeloIndisponivel =
    MODO === "real" && erroConexao === undefined && saude && saude.ollama !== "ok" && saude.ollama !== "mock";
  const indiceIndisponivel =
    MODO === "real" && erroConexao === undefined && saude && saude.ollama === "ok" && !saude.indice?.existe;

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

      {modoAlterarPlano && (
        <div className="conversa__aviso-alterar" role="status">
          <strong>Solicitando alterações no plano semanal</strong>
          <p className="texto-menor">
            Descreva o que deseja ajustar (horários, matérias prioritárias ou carga) para gerar uma nova proposta revisável em <code>/plano?revisao=1</code>.
          </p>
        </div>
      )}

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
              <li key={exemplo}>
                <button
                  type="button"
                  className="botao"
                  onClick={() => {
                    setRascunho(exemplo);
                    campo.current?.focus();
                  }}
                >
                  {exemplo}
                </button>
              </li>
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
                {turno.pergunta && (
                  <div className="conversa__pergunta">
                    <strong>Você</strong>
                    <p>{turno.pergunta}</p>
                  </div>
                )}

                {turno.estado === "pronto" && <RespostaCard resposta={turno.resposta} focar={recente && turno.id > restaurados} />}

                {turno.estado === "plano" && (
                  <article className="conversa__plano-card">
                    <h2>Proposta de planejamento gerada</h2>
                    {turno.plano.mensagem && (
                      <Markdown texto={numerarCitacoes(turno.plano.mensagem.markdown, fontesCitadas(turno.plano))} />
                    )}
                    {turno.plano.proposta ? (
                      <>
                        <p className="texto-menor secundario">
                          Semana de {turno.plano.proposta.semana_inicio} · {turno.plano.proposta.blocos.length} bloco(s) proposto(s). Nada foi salvo ainda — revise antes de confirmar.
                        </p>
                        {!podeConfirmarPlano(turno.plano) && (
                          <div className="falha falha--bloco" role="alert">
                            <p className="falha__mensagem">
                              A proposta possui ajustes pendentes de validação. Você pode revisar os detalhes na tela de planejamento.
                            </p>
                          </div>
                        )}
                        <div className="acoes">
                          <Link
                            className="botao botao--principal"
                            href="/plano?revisao=1"
                            onClick={() => salvarPropostaPendente({ plano: turno.plano, origem: "assistente" })}
                          >
                            Revisar planejamento
                          </Link>
                        </div>
                      </>
                    ) : (
                      <p className="secundario">
                        Não foi possível montar blocos para esta semana. Verifique se há materiais cadastrados ou ajuste seu pedido.
                      </p>
                    )}
                  </article>
                )}

                {turno.estado === "bloqueado" && (
                  <div className="conversa__retorno">
                    <EstadoBloqueio
                      frase={turno.bloqueio.mensagem}
                      causa={causaDoBloqueio(turno.bloqueio.categoria, "pedido")}
                    />
                  </div>
                )}

                {turno.estado === "sistema" && (
                  <div className="conversa__plano-card" role="status">
                    <p>{turno.mensagem}</p>
                    {turno.acaoPlano && (
                      <div className="acoes">
                        <button
                          type="button"
                          className="botao botao--principal"
                          disabled={carregando}
                          onClick={() => { void enviar(turno.acaoPlano!, pipeline, undefined, "plano"); }}
                        >
                          Gerar proposta de plano agora
                        </button>
                      </div>
                    )}
                  </div>
                )}

                {turno.estado === "esperando" && (
                  <p className="conversa__retorno" role="status">
                    {turno.intencao === "plano" ? "Montando proposta de planejamento…" : "Buscando uma resposta…"}
                  </p>
                )}

                {turno.estado === "erro" && (
                  <div className="conversa__retorno">
                    <AvisoErro
                      erro={turno.erro}
                      mensagem={turno.mensagemPadrao}
                      rotuloTentativa="Tentar de novo"
                      tentarNovamente={
                        recente && turno.podeRepetir && !carregando
                          ? () => { void enviar(turno.pergunta, turno.pipeline, turno.id, turno.intencao); }
                          : undefined
                      }
                      acoes={
                        !carregando ? (
                          <button type="button" className="botao" onClick={() => restaurarNoCampo(turno.pergunta)}>
                            Editar pergunta
                          </button>
                        ) : undefined
                      }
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
        <div className="conversa__topo-compor">
          <div className="conversa__menu-wrap">
            <button
              type="button"
              className="botao conversa__menu-btn"
              aria-label="Mais ações (+)"
              aria-haspopup="menu"
              aria-expanded={menuMaisAberto}
              disabled={carregando}
              onClick={() => setMenuMaisAberto((aberto) => !aberto)}
            >
              +
            </button>
            {menuMaisAberto && (
              <div className="conversa__menu" role="menu">
                <button
                  type="button"
                  role="menuitem"
                  className="botao"
                  onClick={() => {
                    setMenuMaisAberto(false);
                    setDialogoAtivo("material");
                  }}
                >
                  Adicionar material (PDF/imagem)
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="botao"
                  onClick={() => {
                    setMenuMaisAberto(false);
                    setErroComp(undefined);
                    setDialogoAtivo("compromisso");
                  }}
                >
                  Adicionar compromisso fixo
                </button>
              </div>
            )}
          </div>

          <div className="conversa__intencao" role="group" aria-label="Tipo de pedido">
            <button
              type="button"
              className="botao"
              aria-pressed={intencao === "pergunta"}
              disabled={carregando}
              onClick={() => setIntencao("pergunta")}
            >
              Pergunta de estudo
            </button>
            <button
              type="button"
              className="botao"
              aria-pressed={intencao === "plano"}
              disabled={carregando}
              onClick={() => setIntencao("plano")}
            >
              Gerar / ajustar plano
            </button>
          </div>

          <PipelineToggle
            valor={pipeline}
            aoMudar={(novo) => {
              escolheuModo.current = true;
              setPipeline(novo);
            }}
          />
        </div>

        <PerguntaForm
          campo={campo}
          texto={rascunho}
          aoEditar={setRascunho}
          carregando={carregando}
          aoEnviar={(pergunta) => { void enviar(pergunta, pipeline); }}
          aoCancelar={cancelar}
        />
      </div>

      {dialogoAtivo && (
        <dialog
          ref={dialogoRef}
          className="conversa__dialogo"
          aria-labelledby="titulo-dialogo-chat"
          onClose={() => setDialogoAtivo(null)}
        >
          <div className="conversa__dialogo-cab">
            <h2 id="titulo-dialogo-chat">
              {dialogoAtivo === "material" ? "Adicionar material no chat" : "Adicionar compromisso fixo"}
            </h2>
            <button
              type="button"
              className="botao"
              disabled={salvandoComp}
              onClick={() => dialogoRef.current?.close()}
            >
              Fechar
            </button>
          </div>

          {dialogoAtivo === "material" ? (
            <FluxoUploadConfirmacao
              aoSalvar={(novos) => {
                dialogoRef.current?.close();
                setDialogoAtivo(null);
                adicionarNotaSistema(
                  `${novos.length} material(is) confirmado(s) no seu acervo e indexado(s) para consulta.`,
                  "Monte meu plano semanal incluindo os novos materiais que acabei de enviar.",
                );
              }}
            />
          ) : (
            <form className="agenda-editor" onSubmit={(e) => { void salvarCompromissoNoChat(e); }} aria-busy={salvandoComp}>
              <label className="campo__etiqueta">
                Título
                <input className="entrada" name="titulo" maxLength={160} required placeholder="Ex.: Aula de Cálculo" />
              </label>
              <fieldset className="agenda-dias">
                <legend>Dias da semana</legend>
                {DIAS_COMPROMISSO.map((dia, indice) => (
                  <label key={dia}>
                    <input type="checkbox" name="dia" value={indice} />
                    {dia}
                  </label>
                ))}
              </fieldset>
              <div className="agenda-horarios">
                <label className="campo__etiqueta">
                  Início
                  <input className="entrada" name="inicio" type="time" required />
                </label>
                <label className="campo__etiqueta">
                  Fim
                  <input className="entrada" name="fim" type="time" required />
                </label>
              </div>
              {erroComp !== undefined && (
                <AvisoErro erro={erroComp} mensagem="Não foi possível salvar o compromisso fixo." />
              )}
              <div className="acoes">
                <button
                  type="button"
                  className="botao"
                  disabled={salvandoComp}
                  onClick={() => dialogoRef.current?.close()}
                >
                  Cancelar
                </button>
                <button type="submit" className="botao botao--principal" disabled={salvandoComp}>
                  {salvandoComp ? "Salvando…" : "Salvar compromisso"}
                </button>
              </div>
            </form>
          )}
        </dialog>
      )}
    </main>
  );
}
