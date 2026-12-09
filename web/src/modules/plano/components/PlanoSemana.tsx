"use client";

import { useCallback, useState } from "react";

import { ApiError } from "@/lib/api";
import type { BlocoPlano, ConfirmarPlanoOut, PreviaPlanoOut } from "@/lib/contrato-jornada";
import { MODO } from "@/lib/modo";
import { Calendario, eventosDaAgenda, intervaloDaVista, useVistaCalendario } from "@/modules/agenda/Calendario";
import { ConexaoAgenda, FeedbackPlano } from "@/modules/agenda/ConexaoAgenda";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { Dialogo } from "@/modules/jornada/Dialogo";
import { FonteModal } from "@/modules/jornada/FonteModal";
import { hoje, rotuloDia, segundaDaSemana, somarDias } from "@/modules/jornada/datas";
import {
  carregarPlano, confirmarPlano, listarCompromissos, novoIdentificador, obterCalendario, obterPerfilDaJornada,
  obterPlano, recalcularPlano,
} from "@/modules/jornada/service";
import { mensagemErro, useLeitura } from "@/modules/jornada/useLeitura";

import { Markdown } from "../Markdown";

type Confirmacao = { chave: string; sincronizar: boolean };
type Revisao = { previa: PreviaPlanoOut; tentativa?: Confirmacao; conflito?: boolean };
type Salvo = { previa: PreviaPlanoOut; resultado: ConfirmarPlanoOut };

export function PlanoSemana() {
  const { propostaMentor, definirPropostaMentor } = useFluxo();
  const { dados: perfil, erro, recarregar } = useLeitura(obterPerfilDaJornada);
  if (erro) return <><p className="falha" role="alert">{erro}</p><button type="button" className="botao" onClick={recarregar}>Carregar perfil</button></>;
  if (!perfil) return <p role="status">Carregando planejamento.</p>;
  return <Planejamento diaAtual={hoje(perfil.perfil?.fuso_horario)} propostaInicial={propostaMentor}
    consumirProposta={() => definirPropostaMentor(null)} />;
}

function Planejamento({ diaAtual, propostaInicial, consumirProposta }: {
  diaAtual: string; propostaInicial: PreviaPlanoOut | null; consumirProposta: () => void;
}) {
  const { sincronizarAgenda, definirSincronizarAgenda } = useFluxo();
  const [semanaAtual] = useState(() => segundaDaSemana(diaAtual));
  const [semana, setSemana] = useState(() => propostaInicial?.proposta.semana_inicio ?? semanaAtual);
  const [data, setData] = useState(semana);
  const [vista, setVista] = useVistaCalendario("Semana");
  const [revisao, setRevisao] = useState<Revisao | null>(() => propostaInicial ? { previa: propostaInicial } : null);
  const [salvo, setSalvo] = useState<Salvo | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState("");
  const [bloco, setBloco] = useState<BlocoPlano>();
  const [fonte, setFonte] = useState<string>();

  const { de, ate } = intervaloDaVista(data, vista);
  const carregarCalendario = useCallback(() => obterCalendario(de, ate), [de, ate]);
  const carregarConfirmado = useCallback(() => obterPlano(semana), [semana]);
  const calendario = useLeitura(carregarCalendario);
  const confirmado = useLeitura(carregarConfirmado);
  const compromissos = useLeitura(listarCompromissos);
  const plano = revisao?.previa ?? salvo?.previa ?? confirmado.dados;
  const claim = salvo?.resultado.reivindicacao_escrita ?? confirmado.dados?.reivindicacao_escrita;
  const exibidos = new Map(calendario.dados?.blocos_confirmados.map((b) => [b.bloco_ocorrencia_id, b]));
  if (plano) {
    const fimDaSemana = somarDias(semana, 6);
    for (const [id, item] of exibidos) {
      if (item.dia >= semana && item.dia <= fimDaSemana) exibidos.delete(id);
    }
    for (const item of plano.proposta.blocos) exibidos.set(item.bloco_ocorrencia_id, item);
  }

  function trocarSemana(nova: string) {
    setSemana(nova);
    setData(nova);
    setRevisao(null);
    setSalvo(null);
    setErro("");
    consumirProposta();
  }

  async function gerar(recalcular = false) {
    setOcupado(true);
    setErro("");
    try {
      const previa = recalcular && revisao ? await recalcularPlano(revisao.previa.previa_id) : await carregarPlano(semana);
      setRevisao({ previa });
      setData(semana);
      if (vista === "Dia" || vista === "Mês") setVista("Semana");
      consumirProposta();
      calendario.recarregar();
      compromissos.recarregar();
    } catch (erro) {
      setErro(mensagemErro(erro));
    } finally {
      setOcupado(false);
    }
  }

  async function confirmar() {
    if (!revisao || revisao.previa.validacao.status === "REPROVADO" || revisao.conflito || ocupado) return;
    const { previa } = revisao;
    const tentativa = revisao.tentativa ?? { chave: novoIdentificador(), sincronizar: sincronizarAgenda };
    setRevisao({ previa, tentativa });
    setOcupado(true);
    setErro("");
    try {
      const resultado = await confirmarPlano(previa, tentativa.chave, tentativa.sincronizar,
        semana > semanaAtual ? "proxima_semana" : "semana_atual");
      setSalvo({ previa, resultado });
      setRevisao(null);
      consumirProposta();
      definirSincronizarAgenda(false);
      confirmado.recarregar();
      calendario.recarregar();
      compromissos.recarregar();
    } catch (erro) {
      const conflito = erro instanceof ApiError && erro.status === 409;
      setRevisao({ previa, tentativa, conflito });
      setErro(conflito ? `${mensagemErro(erro)} Gere uma nova prévia com “Recalcular prévia”.` : mensagemErro(erro));
    } finally {
      setOcupado(false);
    }
  }

  return (
    <div className="pilha">
      <section className="cartao titulo-acoes sem-impressao" aria-label="Preparar plano">
        <div>
          <h2>{revisao ? "Revisar prévia" : "Plano da semana"}</h2>
          <p className="secundario">{rotuloDia(semana)} a {rotuloDia(somarDias(semana, 6))}</p>
        </div>
        <div className="acoes">
          <button type="button" className="botao" disabled={ocupado} aria-label="Semana anterior do plano"
            onClick={() => trocarSemana(somarDias(semana, -7))}>←</button>
          <button type="button" className="botao" disabled={ocupado} onClick={() => trocarSemana(semanaAtual)}>Esta semana</button>
          <button type="button" className="botao" disabled={ocupado} aria-label="Próxima semana do plano"
            onClick={() => trocarSemana(somarDias(semana, 7))}>→</button>
          <button type="button" className="botao botao--principal" onClick={() => void gerar(Boolean(revisao))} disabled={ocupado}>
            {revisao ? "Recalcular prévia" : "Gerar prévia"}
          </button>
        </div>
      </section>
      {ocupado && <p role="status" className="sem-impressao">Atualizando planejamento.</p>}
      {erro && <p className="falha sem-impressao" role="alert">{erro}</p>}
      {confirmado.erro && <p className="falha sem-impressao" role="alert">{confirmado.erro}</p>}
      {claim && <FeedbackPlano claim={claim} />}
      {revisao && (
        <section className="cartao sem-impressao" aria-label="Aprovação da prévia">
          <div className="prosa"><Markdown texto={revisao.previa.mensagem.markdown} /></div>
          {MODO === "mock" && <p className="texto-menor secundario">Grade de exemplo do modo demonstração.</p>}
          <ul className="lista-simples">
            {revisao.previa.validacao.avisos.map((aviso, i) => <li key={i}>{aviso.mensagem}</li>)}
            {revisao.previa.validacao.violacoes.map((violacao, i) => <li key={i} className="falha">{violacao.mensagem}</li>)}
          </ul>
          <div className="acoes">
            <button className="botao botao--principal" type="button" onClick={() => void confirmar()}
              disabled={ocupado || revisao.conflito || revisao.previa.validacao.status !== "APROVADO"}>
              {revisao.tentativa && !revisao.conflito ? "Tentar confirmar novamente" : "Confirmar plano"}
            </button>
            <button className="botao" type="button" disabled={ocupado} onClick={() => {
              setRevisao(null);
              setErro("");
              consumirProposta();
              definirSincronizarAgenda(false);
            }}>Descartar prévia</button>
          </div>
        </section>
      )}
      <div className="grade-plano">
        <Calendario data={data} hoje={diaAtual} vista={vista} navegar={(dia, modo) => { setData(dia); setVista(modo); }}
          eventos={eventosDaAgenda([...exibidos.values()], calendario.dados?.ocupados ?? [], compromissos.dados?.compromissos ?? [])}
          prazos={calendario.dados?.prazos ?? []} selecionar={setBloco}
          ocupado={!calendario.dados && !calendario.erro}
          rotuloImpressao={revisao ? "Prévia em revisão" : undefined} />
        <div className="pilha sem-impressao">
          <ConexaoAgenda bloqueado={ocupado || Boolean(revisao?.tentativa && !revisao.conflito)} />
          {plano && (
            <section className="cartao">
              <h2>Matérias da semana</h2>
              <ul className="lista-simples">
                {[...new Set(plano.proposta.blocos.map((b) => b.disciplina))].map((disciplina) => {
                  const blocos = plano.proposta.blocos.filter((b) => b.disciplina === disciplina);
                  return <li key={disciplina}>{disciplina} · {blocos.reduce((total, b) => total + b.foco_min, 0)} min</li>;
                })}
              </ul>
              {plano.proposta.modo === "reducao_danos" && <p className="aviso aviso--atencao">Plano em modo redução de danos.</p>}
            </section>
          )}
        </div>
      </div>
      {calendario.erro && <p role="alert" className="falha sem-impressao">{calendario.erro}</p>}
      {compromissos.erro && <p role="alert" className="falha sem-impressao">{compromissos.erro}</p>}
      {bloco && (
        <Dialogo titulo={bloco.disciplina} fechar={() => setBloco(undefined)}>
          <p><strong>{rotuloDia(bloco.dia)} · {bloco.inicio.slice(0, 5)}–{bloco.fim.slice(0, 5)}</strong></p>
          <p>{bloco.tecnica} · {bloco.foco_min} min de foco · {bloco.pausa_min} min de pausa</p>
          <p>{bloco.justificativa || bloco.motivo_escolha}</p>
          {[...new Set([bloco.card_id, ...(bloco.fontes ?? []).map((id) =>
            /^artigo_\d{2}_/.test(id) ? id.slice(0, 9) : id,
          )].filter((id): id is string => Boolean(id && /^(card_|artigo_\d{2}$|material_pagina_)/.test(id))))].map((id, indice) => (
            <button type="button" key={id} className="botao" onClick={() => setFonte(id)}>Ver fonte {indice + 1}</button>
          ))}
        </Dialogo>
      )}
      {fonte && <FonteModal id={fonte} fechar={() => setFonte(undefined)} />}
    </div>
  );
}
