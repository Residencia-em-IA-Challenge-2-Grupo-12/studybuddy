"use client";

import { useEffect, useRef, useState } from "react";

import { ApiError, ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { BloqueioError } from "@/lib/veredito";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { EstadoBloqueio, causaDoBloqueio } from "@/modules/fluxo/components/EstadoBloqueio";
import { carregarPlano, confirmarPlano, obterPlanoConfirmado, podeConfirmarPlano, recalcularPlano } from "@/modules/fluxo/service";
import type { Material, PlanoResposta, PropostaGrade } from "@/modules/fluxo/types";
import { listarMateriais } from "@/modules/materiais/service";

import { numerarCitacoes } from "@/modules/assistente/referencias";

import { Markdown } from "../Markdown";
import { descreverProcessamentoPlano } from "../processamento";
import { deslocar, segundaDaSemana } from "../semana";
import "./plano-semanal.css";

const dataDia = new Intl.DateTimeFormat("pt-BR", { weekday: "short", day: "numeric", month: "numeric", timeZone: "UTC" });

function hojeLocal() {
  const agora = new Date();
  return new Date(Date.UTC(agora.getFullYear(), agora.getMonth(), agora.getDate())).toISOString().slice(0, 10);
}

function rotulo(data: string) {
  return dataDia.format(new Date(data + "T00:00:00Z"));
}

/** Fontes dos blocos que a mensagem do mentor cita, na ordem em que aparecem no texto. */
function fontesCitadas(plano?: PlanoResposta): string[] {
  const texto = plano?.mensagem?.markdown.toLowerCase() ?? "";
  const fontes = new Set(plano?.proposta?.blocos.flatMap((bloco) => bloco.fontes ?? []));
  return [...fontes]
    .filter((fonte) => texto.includes(fonte.toLowerCase()))
    .sort((a, b) => texto.indexOf(a.toLowerCase()) - texto.indexOf(b.toLowerCase()));
}

function Grade({ grade, materiais }: { grade: PropostaGrade; materiais: Material[] }) {
  const dias = Array.from({ length: 7 }, (_, i) => deslocar(grade.semana_inicio, i));
  const titulos = new Map(materiais.map((material) => [material.id, material.titulo]));
  return (
    <div className="semana-grade" data-densa={dias.some((dia) => grade.blocos.filter((bloco) => bloco.dia === dia).length > 9)}>
      {dias.map((dia) => {
        const blocos = grade.blocos.filter((bloco) => bloco.dia === dia).sort((a, b) => a.inicio.localeCompare(b.inicio));
        return (
          <section className="semana-dia" key={dia}>
            <h3><time dateTime={dia}>{rotulo(dia)}</time></h3>
            {blocos.length === 0 ? <p className="secundario">Sem atividades</p> : (
              <ul>
                {blocos.map((bloco) => (
                  <li key={bloco.id} data-carga={bloco.carga}>
                    <span>{bloco.inicio.slice(0, 5)}–{bloco.fim.slice(0, 5)}</span>
                    <strong>{bloco.disciplina}</strong>
                    {titulos.get(bloco.material_id) && <span>{titulos.get(bloco.material_id)}</span>}
                    <span>{bloco.tecnica} · Carga {bloco.carga}</span>
                    {bloco.justificativa && (
                      <details className="semana-sem-impressao">
                        <summary>Justificativa</summary>
                        <p>{numerarCitacoes(bloco.justificativa, bloco.fontes ?? [])}</p>
                        {!!bloco.fontes?.length && <ol aria-label="Fontes">{bloco.fontes.map((fonte, indice) => <li key={indice}>{fonte}</li>)}</ol>}
                      </details>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        );
      })}
    </div>
  );
}

function Semana({ inicio, atual, materiais, ocupada, setOcupada }: {
  inicio: string; atual: string; materiais: Material[]; ocupada: boolean; setOcupada: (valor: boolean) => void;
}) {
  const [salvo, setSalvo] = useState<PropostaGrade>();
  const [proposta, setProposta] = useState<PlanoResposta>();
  const [mudancas, setMudancas] = useState<string[]>();
  const [consulta, setConsulta] = useState<"carregando" | "pronta" | "erro">("carregando");
  const [erroConsulta, setErroConsulta] = useState<unknown>();
  const [tentativa, setTentativa] = useState(0);
  const [acao, setAcao] = useState("");
  const [erro, setErro] = useState<unknown>();
  const [mensagemPadraoErro, setMensagemPadraoErro] = useState("");
  const [bloqueio, setBloqueio] = useState<BloqueioError>();
  const [aviso, setAviso] = useState("");
  const [perdidas, setPerdidas] = useState<string[]>([]);
  const executando = useRef(false);
  const controleAcao = useRef<AbortController | null>(null);

  useEffect(() => {
    const controle = new AbortController();
    const busca = MODO === "mock"
      ? carregarPlano(undefined, controle.signal).then((dados) => { if (!controle.signal.aborted) setProposta(dados); })
      : obterPlanoConfirmado(inicio, controle.signal).then((dados) => {
        if (!controle.signal.aborted) setSalvo(dados.proposta);
      });
    busca.then(() => {
      if (!controle.signal.aborted) {
        setErroConsulta(undefined);
        setConsulta("pronta");
      }
    }).catch((falha: unknown) => {
      if (controle.signal.aborted || ehCancelamento(falha)) return;
      if (falha instanceof ApiError && falha.status === 404) {
        setErroConsulta(undefined);
        setConsulta("pronta");
      } else {
        setErroConsulta(falha);
        setConsulta("erro");
      }
    });
    return () => {
      controle.abort();
      controleAcao.current?.abort();
    };
  }, [inicio, tentativa]);

  async function executar(
    rotuloAcao: string,
    trabalho: (signal: AbortSignal) => Promise<void>,
    falhaPadrao: string,
    permiteCancelar = false,
  ) {
    if (executando.current) return;
    const controle = new AbortController();
    if (permiteCancelar) controleAcao.current = controle;
    executando.current = true;
    setOcupada(true);
    setAcao(rotuloAcao);
    setErro(undefined);
    setMensagemPadraoErro(falhaPadrao);
    setBloqueio(undefined);
    setAviso("");
    try {
      await trabalho(controle.signal);
    } catch (falha) {
      if (controle.signal.aborted || ehCancelamento(falha)) {
        setAviso("Operação cancelada.");
        return;
      }
      if (falha instanceof BloqueioError) setBloqueio(falha);
      else setErro(falha);
    } finally {
      if (controleAcao.current === controle) controleAcao.current = null;
      executando.current = false;
      setOcupada(false);
      setAcao("");
    }
  }

  function cancelarAcao() {
    if (!controleAcao.current) return;
    controleAcao.current.abort();
    controleAcao.current = null;
    executando.current = false;
    setOcupada(false);
    setAcao("");
    setAviso("Operação cancelada.");
  }

  function solicitarRecalculo(motivo: "checkin" | "sessoes_nao_cumpridas") {
    return executar(
      "Recalculando…",
      async (signal) => {
        const revisao = await recalcularPlano(motivo, motivo === "checkin" ? [] : perdidas, inicio, signal);
        if (!revisao.plano_atual) throw new Error();
        setSalvo(revisao.plano_atual);
        setProposta(revisao.plano);
        setMudancas(revisao.mudancas);
        setPerdidas([]);
      },
      "Não foi possível recalcular. O plano confirmado continua valendo.",
      true,
    );
  }

  const grade = proposta?.proposta ?? salvo;
  const sessoesAnteriores = salvo?.blocos.filter((bloco) => bloco.dia < hojeLocal()) ?? [];
  const titulos = new Map(materiais.map((material) => [material.id, material.titulo]));
  const citadas = fontesCitadas(proposta);
  const semanaPassada = MODO === "real" && inicio < atual;
  const semSessoes = !!proposta?.proposta && proposta.aprovado !== false && proposta.proposta.blocos.length === 0;
  const minutos = grade?.blocos.reduce((soma, bloco) => soma + bloco.foco_min, 0) ?? 0;
  const estado = proposta?.proposta ? (mudancas ? "Proposta de ajuste" : "Proposta de plano") : "Plano confirmado";
  const processamento = descreverProcessamentoPlano(proposta, MODO);

  if (consulta === "carregando") return <p role="status">Consultando planejamento…</p>;
  if (consulta === "erro" && !grade) return (
    <AvisoErro
      titulo="Não foi possível consultar o planejamento"
      erro={erroConsulta}
      mensagem="Não foi possível consultar o planejamento."
      tentarNovamente={() => { setConsulta("carregando"); setTentativa((n) => n + 1); }}
    />
  );

  return (
    <>
      {consulta === "erro" && (
        <AvisoErro
          titulo="Não foi possível atualizar o planejamento — exibindo dados já carregados"
          erro={erroConsulta}
          mensagem="Não foi possível consultar o planejamento."
          tentarNovamente={() => { setConsulta("carregando"); setTentativa((n) => n + 1); }}
        />
      )}
      {grade && (
        <section className="semana-cartao" aria-label="Grade semanal">
          <div className="semana-resumo">
            <div>
              <h2>{estado}</h2>
              <p>{rotulo(grade.semana_inicio)} a {rotulo(deslocar(grade.semana_inicio, 6))} · {grade.blocos.length} blocos · {minutos} min de foco</p>
              {grade.modo === "reducao_danos" && <p>Semana com carga reduzida</p>}
            </div>
            <button className="botao semana-sem-impressao" onClick={() => window.print()}>Imprimir semana</button>
          </div>
          <Grade grade={grade} materiais={materiais} />
        </section>
      )}
      <div className="semana-sem-impressao semana-feedback">
        {processamento && (
          <div className="nota-processamento" role="status">
            <strong>{processamento.rotulo}</strong>
            <p className="texto-menor secundario">{processamento.detalhe}</p>
          </div>
        )}
        {!salvo && !proposta && (
          <>
            <p>{semanaPassada ? "Esta semana já passou e não teve plano confirmado." : "Nenhum plano confirmado para esta semana."}</p>
            {!semanaPassada && <div className="acoes">
              <button className="botao botao--principal" disabled={ocupada} onClick={() => executar(
                "Gerando proposta…",
                async (signal) => {
                  setProposta(await carregarPlano(inicio, signal));
                },
                "Não foi possível gerar o plano. Confira sua conexão e a disponibilidade dos serviços e tente novamente.",
                true,
              )}>Gerar plano</button>
              {ocupada && controleAcao.current && (
                <button className="botao" type="button" onClick={cancelarAcao}>Cancelar</button>
              )}
            </div>}
          </>
        )}
        {mudancas && (
          <section>
            <h2>O que mudou</h2>
            <p>Seu plano confirmado continua valendo até você aceitar esta proposta.</p>
            <ul>{mudancas.map((mudanca, indice) => <li key={indice}>{mudanca}</li>)}</ul>
          </section>
        )}
        {proposta?.mensagem && (
          <section>
            <h2>Mensagem do mentor</h2>
            <Markdown texto={numerarCitacoes(proposta.mensagem.markdown, citadas)} />
            {citadas.length > 0 && (
              <>
                <h3>Fontes</h3>
                <ol className="mensagem__lista">{citadas.map((fonte) => <li key={fonte}>{fonte}</li>)}</ol>
              </>
            )}
          </section>
        )}
        {!!grade?.fora_da_grade.length && (
          <section><h2>Ficaram fora da grade</h2>
            <ul>{grade.fora_da_grade.map((id) => <li key={id}>{titulos.get(id) ?? "Material indisponível"}</li>)}</ul>
          </section>
        )}
        {proposta && !podeConfirmarPlano(proposta) && (
          <section className="falha falha--bloco" role="alert">
            <p className="falha__mensagem">A proposta não passou pela validação ou o serviço não retornou uma grade viável.</p>
            {proposta.validacao?.violacoes.map((violacao, indice) => <p key={indice} className="falha__mensagem">{violacao.mensagem}</p>)}
          </section>
        )}
        {(salvo || proposta) && (
          <div className="acoes">
            {proposta ? (
              <>
                <button className="botao" disabled={ocupada} onClick={() => {
                  setProposta(undefined);
                  setMudancas(undefined);
                  setErro(undefined);
                  setBloqueio(undefined);
                  if (salvo) setAviso("Seu plano confirmado foi mantido.");
                }}>{salvo ? "Manter plano atual" : "Descartar proposta"}</button>
                <button className="botao botao--principal" disabled={ocupada || semSessoes || !podeConfirmarPlano(proposta)} onClick={() => executar(
                  "Confirmando plano…",
                  async () => {
                    if (!proposta.proposta) return;
                    const resultado = await confirmarPlano(proposta.proposta);
                    if (!resultado.confirmado) throw new Error();
                    // O servidor mantém as sessões dos dias que já passaram: relê o plano como ficou gravado
                    const gravado = MODO === "real"
                      ? await obterPlanoConfirmado(inicio).then((dados) => dados.proposta).catch(() => undefined)
                      : undefined;
                    setSalvo(gravado ?? proposta.proposta);
                    setProposta(undefined);
                    setMudancas(undefined);
                    setAviso("Plano confirmado e salvo no StudyBuddy.");
                  },
                  "Não foi possível confirmar o plano. A proposta continua disponível para tentar novamente.",
                )}>Confirmar plano</button>
              </>
            ) : !semanaPassada && MODO === "real" && (
              <>
                <button className="botao" disabled={ocupada} onClick={() => solicitarRecalculo("checkin")}>
                  Recalcular com o último check-in
                </button>
                {ocupada && controleAcao.current && (
                  <button className="botao" type="button" onClick={cancelarAcao}>Cancelar</button>
                )}
              </>
            )}
          </div>
        )}
        {MODO === "real" && inicio === atual && !proposta && sessoesAnteriores.length > 0 && (
          <details>
            <summary>Redistribuir sessões não cumpridas</summary>
            <fieldset disabled={ocupada}>
              <legend>Selecione as sessões não cumpridas</legend>
              <ul className="lista-simples">
                {sessoesAnteriores.map((bloco) => (
                  <li key={bloco.id}>
                    <label>
                      <input type="checkbox" checked={perdidas.includes(bloco.id)} onChange={(evento) => {
                        const marcada = evento.currentTarget.checked;
                        setPerdidas((lista) => marcada ? [...lista, bloco.id] : lista.filter((id) => id !== bloco.id));
                      }} /> {rotulo(bloco.dia)} · {bloco.inicio.slice(0, 5)} · {bloco.disciplina}
                    </label>
                  </li>
                ))}
              </ul>
              <button className="botao" disabled={perdidas.length === 0} onClick={() => solicitarRecalculo("sessoes_nao_cumpridas")}>Propor redistribuição</button>
            </fieldset>
          </details>
        )}
        {acao && <p role="status">{acao}</p>}
        {aviso && <p role="status">{aviso}</p>}
        {erro !== undefined && (
          <AvisoErro
            erro={erro}
            mensagem={mensagemPadraoErro || "Não foi possível concluir a operação no planejamento."}
          />
        )}
        {bloqueio && <EstadoBloqueio frase={bloqueio.mensagem} causa={causaDoBloqueio(bloqueio.categoria, "pedido")} />}
      </div>
    </>
  );
}

export function PlanoSemana() {
  const [atual] = useState(() => segundaDaSemana(hojeLocal()));
  const [inicio, setInicio] = useState(atual);
  const [ocupada, setOcupada] = useState(false);
  const [materiais, setMateriais] = useState<Material[]>([]);

  useEffect(() => {
    if (MODO !== "real") return;
    const controle = new AbortController();
    listarMateriais(controle.signal).then((lista) => {
      if (!controle.signal.aborted) setMateriais(lista);
    }).catch(() => {});
    return () => controle.abort();
  }, []);

  return (
    <>
      {MODO === "real" && (
        <div className="semana-nav semana-sem-impressao">
          <button className="botao" disabled={ocupada} onClick={() => setInicio(deslocar(inicio, -7))}>Semana anterior</button>
          <p role="status">{rotulo(inicio)} a {rotulo(deslocar(inicio, 6))}</p>
          <button className="botao" disabled={ocupada} onClick={() => setInicio(deslocar(inicio, 7))}>Próxima semana</button>
        </div>
      )}
      <Semana key={inicio} inicio={inicio} atual={atual} materiais={materiais} ocupada={ocupada} setOcupada={setOcupada} />
    </>
  );
}
