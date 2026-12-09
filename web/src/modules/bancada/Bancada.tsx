"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useState } from "react";

import type { BlocoPlano, CheckinDiarioOut, PerfilProntidaoOut } from "@/lib/contrato-jornada";
import { Calendario, eventosDaAgenda, intervaloDaVista, useVistaCalendario } from "@/modules/agenda/Calendario";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { formatarDia, hoje, rotuloDia, segundaDaSemana, somarDias } from "@/modules/jornada/datas";
import { carregarPlano, listarCompromissos, obterCalendario, obterCheckins, obterPerfilDaJornada, obterPlano } from "@/modules/jornada/service";
import { mensagemErro, useLeitura } from "@/modules/jornada/useLeitura";

import { Assistente } from "./Assistente";
import { CheckinDeck } from "./CheckinDeck";
import { Pendencias } from "./Pendencias";

export function Bancada() {
  const { dados: perfil, erro, recarregar } = useLeitura(obterPerfilDaJornada);
  if (erro) return (
    <div>
      <p role="alert" className="falha">{erro}</p>
      <button type="button" className="botao" onClick={recarregar}>Tentar novamente</button>
    </div>
  );
  return perfil ? <Hoje perfil={perfil} /> : <p role="status">Carregando sua bancada.</p>;
}

function Hoje({ perfil }: { perfil: PerfilProntidaoOut }) {
  const dia = hoje(perfil.perfil?.fuso_horario);
  const semana = segundaDaSemana(dia);
  const fimSemana = somarDias(semana, 6);
  const router = useRouter();
  const { definirPropostaMentor } = useFluxo();
  const [vista, setVista] = useVistaCalendario("Semana");
  const [data, setData] = useState(dia);
  const [deck, setDeck] = useState<"Rápido" | "Sessão" | "Meus padrões">();
  const [bloco, setBloco] = useState<BlocoPlano>();
  const [registro, setRegistro] = useState<CheckinDiarioOut>();
  const [gerando, setGerando] = useState(false);
  const [erro, setErro] = useState("");
  const { de, ate } = intervaloDaVista(data, vista);
  const carregarAgenda = useCallback(() => obterCalendario(de, ate), [de, ate]);
  const carregarCheckins = useCallback(() => obterCheckins(semana, fimSemana), [semana, fimSemana]);
  const carregarConfirmado = useCallback(() => obterPlano(semana), [semana]);
  const fimPrazos = somarDias(dia, 6);
  const carregarPrazos = useCallback(() => obterCalendario(dia, fimPrazos), [dia, fimPrazos]);
  const agenda = useLeitura(carregarAgenda);
  const compromissos = useLeitura(listarCompromissos);
  const confirmados = useLeitura(carregarConfirmado);
  const checkins = useLeitura(carregarCheckins);
  const proximos = useLeitura(carregarPrazos);

  const planejados = confirmados.dados?.proposta.blocos ?? [];
  const blocosHoje = planejados.filter((item) => item.dia === dia);
  const blocosAgenda = new Map([...planejados, ...(agenda.dados?.blocos_confirmados ?? [])]
    .map((item) => [item.bloco_ocorrencia_id, item]));
  const blocosAssistente = [...blocosAgenda.values()];
  const escolhido = bloco && blocosAgenda.get(bloco.bloco_ocorrencia_id);
  const diario = (registro?.data === dia ? registro : undefined) ?? checkins.dados?.diarios.find((item) => item.data === dia);
  const concluidos = new Set(checkins.dados?.sessoes.filter((s) => s.status === "concluido").map((s) => s.bloco_ocorrencia_id));
  const totalConcluido = planejados.filter((item) => concluidos.has(item.bloco_ocorrencia_id)).length;
  const pendencias = perfil.pendencias.filter((p) => p.codigo !== "CHECKIN_DIARIO" || !diario);

  async function gerarPrevia() {
    if (gerando) return;
    setGerando(true);
    setErro("");
    try {
      definirPropostaMentor(await carregarPlano(semana));
      router.push("/plano");
    } catch (erro) {
      setErro(mensagemErro(erro));
    } finally {
      setGerando(false);
    }
  }

  return (
    <div className="pilha">
      <p className="secundario data-hoje">{formatarDia(dia, { weekday: "long", day: "numeric", month: "long" })}</p>
      <div className="grade-resumo sem-impressao">
        <section className="cartao cartao--destaque">
          <h2>Semana de estudos</h2>
          {confirmados.dados ? (
            <>
              <p className="numero-destaque">{planejados.length - totalConcluido} <span>sessões restantes</span></p>
              <progress max={Math.max(planejados.length, 1)} value={totalConcluido} aria-label="Sessões da semana concluídas" />
              <p className="texto-menor">{totalConcluido} de {planejados.length} concluídas</p>
            </>
          ) : <p>{confirmados.erro ? "Plano indisponível." : confirmados.dados === null ? "Você ainda não confirmou um plano para esta semana." : "Consultando plano da semana."}</p>}
          <div className="acoes">
            <Link className="botao" href="/plano">Ver planejamento</Link>
            <button type="button" className="botao" disabled={gerando} onClick={() => void gerarPrevia()}>
              {gerando ? "Gerando…" : "Gerar prévia"}
            </button>
          </div>
        </section>
        <section className="cartao">
          <h2>Como você está hoje?</h2>
          <p className="secundario">{diario
            ? diario.pulado ? "Check-in pulado hoje." : "Seu check-in de hoje foi registrado."
            : "Registre como você está para informar seu próximo plano."}</p>
          <div className="acoes">
            <button type="button" className="botao botao--principal" onClick={() => setDeck("Rápido")}>Abrir check-in</button>
            <button type="button" className="botao" onClick={() => setDeck("Meus padrões")}>Meus padrões</button>
          </div>
        </section>
      </div>
      {pendencias.length > 0 ? (
        <div className="sem-impressao"><Pendencias itens={pendencias} checkin={() => setDeck("Rápido")} previa={() => void gerarPrevia()} /></div>
      ) : <p className="aviso aviso--sucesso sem-impressao" role="status">Sua rotina está pronta para planejar.</p>}
      {erro && <p className="falha sem-impressao" role="alert">{erro}</p>}

      <div className="grade-bancada">
        <div className="pilha">
          <Calendario data={data} hoje={dia} vista={vista}
            navegar={(novoDia, modo) => { setData(novoDia); setVista(modo); }}
            eventos={eventosDaAgenda(blocosAssistente, agenda.dados?.ocupados ?? [], compromissos.dados?.compromissos ?? [])}
            prazos={agenda.dados?.prazos ?? []} selecionar={setBloco} ocupado={!agenda.dados && !agenda.erro} />
          {agenda.erro && <p className="falha sem-impressao" role="alert">{agenda.erro} <button type="button" className="botao-texto" onClick={agenda.recarregar}>Recarregar agenda</button></p>}
          <section className="cartao sem-impressao" aria-label="Sessões de hoje">
            <div className="titulo-acoes">
              <h2>Sessões de hoje</h2>
              {blocosHoje.length > 0 && <button type="button" className="botao" onClick={() => setDeck("Sessão")}>Registrar sessão</button>}
            </div>
            {blocosHoje.length ? (
              <ul className="lista-compromissos">
                {blocosHoje.map((item) => (
                  <li key={item.bloco_ocorrencia_id} className="titulo-acoes">
                    <span><strong>{item.disciplina}</strong> · {item.inicio.slice(0, 5)}–{item.fim.slice(0, 5)}</span>
                    {concluidos.has(item.bloco_ocorrencia_id) && <span className="texto-menor secundario">Concluída</span>}
                  </li>
                ))}
              </ul>
            ) : <p className="secundario">{confirmados.dados === undefined && !confirmados.erro ? "Carregando sessões." : "Nenhuma sessão confirmada para hoje."}</p>}
          </section>
        </div>
        <div className="pilha sem-impressao">
          <Assistente blocos={blocosAssistente} selecionado={escolhido} selecionar={setBloco} semana={segundaDaSemana(data)}
            checkin={() => setDeck("Rápido")} previa={() => void gerarPrevia()} />
          <section className="cartao" aria-label="Prazos dos próximos sete dias">
            <h2>Próximos 7 dias</h2>
            {proximos.dados ? (
              proximos.dados.prazos.length ? <ul className="lista-simples">{proximos.dados.prazos.map((item, i) => (
                <li key={i}><time dateTime={item.data}>{rotuloDia(item.data)}</time> · {item.titulo}</li>
              ))}</ul> : <p className="secundario">Nenhum prazo neste período.</p>
            ) : <p role={proximos.erro ? "alert" : "status"}>{proximos.erro ?? "Carregando prazos."}</p>}
          </section>
        </div>
      </div>
      {[checkins.erro, confirmados.erro, compromissos.erro].filter(Boolean).map((falha, i) =>
        <p key={i} role="alert" className="falha sem-impressao">{falha}</p>)}

      {deck && (
        <CheckinDeck data={dia} semana={semana} fim={fimSemana} inicial={deck} plano={confirmados.dados} checkins={checkins.dados}
          blocos={planejados} fechar={() => setDeck(undefined)} atualizado={(novo) => {
            if (novo) setRegistro(novo);
            checkins.recarregar();
          }} />
      )}
    </div>
  );
}
