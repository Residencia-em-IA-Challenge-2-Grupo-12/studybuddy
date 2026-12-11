"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { ApiError, ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { BloqueioError } from "@/lib/veredito";
import { useSessao } from "@/modules/conta/SessaoProvider";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { EstadoBloqueio, causaDoBloqueio } from "@/modules/fluxo/components/EstadoBloqueio";
import {
  concluirSessao,
  confirmarPlano,
  enviarCheckin,
  listarHistoricoSessoes,
  listarPrazosProximos,
  obterPlanoConfirmadoAtual,
  obterPlanoVigente,
  obterUltimoCheckin,
  podeConfirmarPlano,
  recalcularPlano,
} from "@/modules/fluxo/service";
import type {
  BlocoEstudo,
  PlanoConfirmadoSalvo,
  PrazoItem,
  RecalculoResposta,
  RegistroHistoricoEstudo,
  UltimoCheckIn,
} from "@/modules/fluxo/types";
import { blocoConcluido, ocorrenciaDoBloco } from "@/modules/plano/ocorrencia";
import { segundaDaSemana } from "@/modules/plano/semana";

import "./hoje.css";

const NIVEIS_ENERGIA = [
  { valor: 1, rotulo: "Muito baixa" },
  { valor: 2, rotulo: "Baixa" },
  { valor: 3, rotulo: "Média" },
  { valor: 4, rotulo: "Boa" },
  { valor: 5, rotulo: "Alta" },
] as const;

const DIAS_SEMANA = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"] as const;

function hojeIsoLocal(): string {
  const agora = new Date();
  const ano = agora.getFullYear();
  const mes = String(agora.getMonth() + 1).padStart(2, "0");
  const dia = String(agora.getDate()).padStart(2, "0");
  return `${ano}-${mes}-${dia}`;
}

function minutosDoBloco(bloco: BlocoEstudo): number {
  const [hi, mi] = bloco.inicio.split(":").map(Number);
  const [hf, mf] = bloco.fim.split(":").map(Number);
  const diff = (hf * 60 + mf) - (hi * 60 + mi);
  return Number.isFinite(diff) && diff > 0 ? diff : Math.max(15, bloco.foco_min || 50);
}

function dataCurta(iso: string): string {
  return new Intl.DateTimeFormat("pt-BR", { day: "2-digit", month: "2-digit", timeZone: "UTC" }).format(
    new Date(`${iso}T00:00:00Z`),
  );
}

function formatarMinutos(total: number): string {
  if (total < 60) return `${total} min`;
  const h = Math.floor(total / 60);
  const m = total % 60;
  return m === 0 ? `${h}h` : `${h}h ${m}min`;
}

function textoDiasRestantes(dias: number): string {
  if (dias <= 0) return "Hoje";
  if (dias === 1) return "Amanhã";
  return `Em ${dias} dias`;
}

type CelulaCalendario = {
  iso: string;
  numero: number;
} | null;

function gerarGradeMes(hojeIso: string): { rotuloMes: string; celulas: CelulaCalendario[] } {
  const [ano, mes] = hojeIso.split("-").map(Number);
  const primeiroDia = new Date(ano, mes - 1, 1);
  const ultimoDia = new Date(ano, mes, 0).getDate();
  const offsetSegunda = (primeiroDia.getDay() + 6) % 7;

  const celulas: CelulaCalendario[] = [];
  for (let i = 0; i < offsetSegunda; i++) celulas.push(null);
  for (let d = 1; d <= ultimoDia; d++) {
    const iso = `${ano}-${String(mes).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    celulas.push({ iso, numero: d });
  }
  while (celulas.length % 7 !== 0) celulas.push(null);

  const rotuloMes = new Intl.DateTimeFormat("pt-BR", { month: "long", year: "numeric" }).format(primeiroDia);
  return { rotuloMes: rotuloMes.charAt(0).toUpperCase() + rotuloMes.slice(1), celulas };
}

export function HojePainel() {
  const router = useRouter();
  const { conta, carregando: carregandoConta } = useSessao();

  const hojeIso = useMemo(() => hojeIsoLocal(), []);
  const { rotuloMes, celulas } = useMemo(() => gerarGradeMes(hojeIso), [hojeIso]);

  const [avisoTopo, setAvisoTopo] = useState<string | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [erroGeral, setErroGeral] = useState<unknown>();

  const [plano, setPlano] = useState<PlanoConfirmadoSalvo | null>(null);
  const [historico, setHistorico] = useState<RegistroHistoricoEstudo[]>([]);
  const [prazos, setPrazos] = useState<PrazoItem[]>([]);
  const [ultimoCheckin, setUltimoCheckin] = useState<UltimoCheckIn | null>(null);

  const [concluindoId, setConcluindoId] = useState<string | null>(null);
  const [erroSessao, setErroSessao] = useState<unknown>();
  const [avisoSessao, setAvisoSessao] = useState<string | null>(null);

  const [adiandoId, setAdiandoId] = useState<string | null>(null);
  const [blocoAdiado, setBlocoAdiado] = useState<BlocoEstudo | null>(null);
  const [propostaAdiamento, setPropostaAdiamento] = useState<RecalculoResposta | null>(null);
  const [confirmandoAdiamento, setConfirmandoAdiamento] = useState(false);
  const [erroAdiamento, setErroAdiamento] = useState<unknown>();
  const [bloqueioAdiamento, setBloqueioAdiamento] = useState<BloqueioError>();

  const [energiaRapida, setEnergiaRapida] = useState<number | null>(null);
  const [salvandoRapido, setSalvandoRapido] = useState(false);
  const [erroRapido, setErroRapido] = useState<unknown>();
  const [avisoRapido, setAvisoRapido] = useState<string | null>(null);

  const [diaSelecionado, setDiaSelecionado] = useState<string | null>(null);

  const carregarDados = useCallback(async (signal?: AbortSignal) => {
    setCarregando(true);
    setErroGeral(undefined);

    const [resPlano, resHistorico, resPrazos, resCheckin] = await Promise.allSettled([
      obterPlanoVigente(segundaDaSemana(hojeIsoLocal()), signal),
      listarHistoricoSessoes(undefined, signal),
      listarPrazosProximos(31, signal),
      obterUltimoCheckin(signal).catch((falha: unknown) => {
        if (falha instanceof ApiError && falha.status === 404) return null;
        throw falha;
      }),
    ]);

    if (signal?.aborted) return;

    let primeiraFalha: unknown;

    if (resPlano.status === "fulfilled") setPlano(resPlano.value);
    else if (!ehCancelamento(resPlano.reason)) primeiraFalha ??= resPlano.reason;

    if (resHistorico.status === "fulfilled") setHistorico(resHistorico.value);
    else if (!ehCancelamento(resHistorico.reason)) primeiraFalha ??= resHistorico.reason;

    if (resPrazos.status === "fulfilled") setPrazos(resPrazos.value);
    else if (!ehCancelamento(resPrazos.reason)) primeiraFalha ??= resPrazos.reason;

    if (resCheckin.status === "fulfilled") {
      setUltimoCheckin(resCheckin.value);
      if (resCheckin.value) setEnergiaRapida(resCheckin.value.checkin.energia);
    } else if (!ehCancelamento(resCheckin.reason)) {
      primeiraFalha ??= resCheckin.reason;
    }

    if (primeiraFalha !== undefined) setErroGeral(primeiraFalha);
    setCarregando(false);
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("checkin") === "ajustado") {
      setAvisoTopo("Seu dia foi atualizado com o ajuste proposto pelo check-in.");
    } else if (params.get("plano") === "confirmado") {
      setAvisoTopo("Plano semanal confirmado e salvo no StudyBuddy.");
    }
    const controle = new AbortController();
    void carregarDados(controle.signal);
    return () => controle.abort();
  }, [carregarDados]);

  const blocosSemana = useMemo(() => plano?.proposta.blocos ?? [], [plano]);
  const blocosHoje = useMemo(
    () => blocosSemana.filter((bloco) => bloco.dia === hojeIso),
    [blocosSemana, hojeIso],
  );
  // As fixtures do modo mock têm data fixa: lá o plano inteiro aparece
  const proximos = MODO === "mock" ? blocosSemana : blocosSemana.filter((bloco) => bloco.dia > hojeIso);
  const blocosVisiveis = blocosHoje.length > 0 ? blocosHoje : proximos.slice(0, 6);
  const mostrandoSemana = blocosHoje.length === 0 && blocosSemana.length > 0;

  const progressoCiclo = useMemo(() => {
    const totalSessoes = blocosSemana.length;
    const concluidasSessoes = blocosSemana.filter((bloco) => blocoConcluido(bloco, historico)).length;
    const minutosPlanejados = blocosSemana.reduce((acc, b) => acc + minutosDoBloco(b), 0);
    const semanaRef = plano?.semana_inicio ?? segundaDaSemana(hojeIso);
    const fimSemana = new Date(`${semanaRef}T00:00:00Z`);
    fimSemana.setUTCDate(fimSemana.getUTCDate() + 6);
    const fimIso = fimSemana.toISOString().slice(0, 10);

    const minutosEstudados = historico
      .filter((item) => item.concluido && item.dia >= semanaRef && item.dia <= fimIso)
      .reduce((acc, item) => acc + item.minutos_estudados, 0);

    const percentual = totalSessoes > 0 ? Math.round((concluidasSessoes / totalSessoes) * 100) : 0;
    return { totalSessoes, concluidasSessoes, minutosPlanejados, minutosEstudados, percentual };
  }, [blocosSemana, historico, plano?.semana_inicio, hojeIso]);

  const prazos7Dias = useMemo(
    () => prazos.filter((item) => item.dias_restantes <= 7),
    [prazos],
  );

  const mapaPrazosPorDia = useMemo(() => {
    const mapa = new Map<string, PrazoItem[]>();
    for (const item of prazos) {
      const lista = mapa.get(item.prazo) ?? [];
      lista.push(item);
      mapa.set(item.prazo, lista);
    }
    return mapa;
  }, [prazos]);

  const diasComSessao = useMemo(() => new Set(blocosSemana.map((b) => b.dia)), [blocosSemana]);

  async function handleConcluir(bloco: BlocoEstudo) {
    if (concluindoId) return;
    setConcluindoId(bloco.id);
    setErroSessao(undefined);
    setAvisoSessao(null);
    const duracao = minutosDoBloco(bloco);
    try {
      const salvo = await concluirSessao({
        material_id: bloco.material_id,
        dia: bloco.dia,
        minutos_estudados: duracao,
        planejado_min: duracao,
        bloco_ocorrencia_id: ocorrenciaDoBloco(bloco),
        tecnica: bloco.tecnica,
        concluido: true,
      });
      setHistorico((atual) => [salvo, ...atual.filter((item) => item.id !== salvo.id)]);
      setAvisoSessao(`Sessão "${bloco.disciplina}" marcada como concluída.`);
    } catch (falha) {
      setErroSessao(falha);
    } finally {
      setConcluindoId(null);
    }
  }

  async function handleAdiar(bloco: BlocoEstudo) {
    if (adiandoId || confirmandoAdiamento) return;
    setAdiandoId(bloco.id);
    setBlocoAdiado(bloco);
    setPropostaAdiamento(null);
    setErroAdiamento(undefined);
    setBloqueioAdiamento(undefined);
    setAvisoSessao(null);
    try {
      const resultado = await recalcularPlano(
        "sessoes_nao_cumpridas",
        [bloco.id],
        plano?.semana_inicio,
      );
      setPropostaAdiamento(resultado);
    } catch (falha) {
      if (falha instanceof BloqueioError) setBloqueioAdiamento(falha);
      else setErroAdiamento(falha);
    } finally {
      setAdiandoId(null);
    }
  }

  async function handleConfirmarAdiamento() {
    if (!propostaAdiamento?.plano.proposta || !podeConfirmarPlano(propostaAdiamento.plano) || confirmandoAdiamento) {
      return;
    }
    setConfirmandoAdiamento(true);
    setErroAdiamento(undefined);
    setBloqueioAdiamento(undefined);
    try {
      const confirmacao = await confirmarPlano(propostaAdiamento.plano.proposta);
      // O servidor mantém as sessões passadas e as concluídas: relê o plano como ficou gravado
      const gravado = MODO === "real"
        ? await obterPlanoConfirmadoAtual(confirmacao.semana_inicio).catch(() => null)
        : null;
      setPlano(gravado ?? {
        semana_inicio: confirmacao.semana_inicio,
        confirmado_em: confirmacao.confirmado_em,
        proposta: propostaAdiamento.plano.proposta,
      });
      setPropostaAdiamento(null);
      setBlocoAdiado(null);
      setAvisoSessao("Plano atualizado com o adiamento confirmado.");
    } catch (falha) {
      if (falha instanceof BloqueioError) setBloqueioAdiamento(falha);
      else setErroAdiamento(falha);
    } finally {
      setConfirmandoAdiamento(false);
    }
  }

  async function handleCheckinRapido(nivel: number) {
    if (salvandoRapido) return;
    setEnergiaRapida(nivel);
    setErroRapido(undefined);
    setAvisoRapido(null);

    if (!ultimoCheckin) {
      router.push(`/check-in?energia=${nivel}`);
      return;
    }

    setSalvandoRapido(true);
    try {
      const registrado = await enviarCheckin({
        energia: nivel,
        horas_sono: ultimoCheckin.checkin.horas_sono,
        estresse: ultimoCheckin.checkin.estresse,
      });
      setUltimoCheckin({
        data_referencia: registrado.data_referencia,
        indice_capacidade: registrado.indice_capacidade,
        humor: registrado.humor,
        qualidade_sono: registrado.qualidade_sono,
        fadiga: registrado.fadiga,
        checkin: {
          energia: registrado.energia,
          horas_sono: registrado.horas_sono,
          estresse: registrado.estresse,
        },
      });
      const pct = new Intl.NumberFormat("pt-BR", { style: "percent" }).format(registrado.indice_capacidade);
      setAvisoRapido(`Check-in rápido salvo (capacidade atual: ${pct}).`);
    } catch (falha) {
      setErroRapido(falha);
    } finally {
      setSalvandoRapido(false);
    }
  }

  const primeiroNome = conta?.nome?.trim().split(/\s+/)[0] || "Estudante";
  const consentimentoRevogado = conta?.consentimento_ativo === false;
  const prazosDiaSelecionado = diaSelecionado ? mapaPrazosPorDia.get(diaSelecionado) ?? [] : [];

  return (
    <main className="hoje">
      <header className="hoje__cabecalho">
        <div>
          <h1>{carregandoConta && !conta ? "Olá!" : `Olá, ${primeiroNome}`}</h1>
          <p className="secundario">
            {new Intl.DateTimeFormat("pt-BR", {
              weekday: "long",
              day: "numeric",
              month: "long",
            }).format(new Date())}
          </p>
        </div>
        <div className="acoes">
          <Link className="botao botao--principal" href="/check-in">Fazer check-in</Link>
          <Link className="botao" href="/plano">Planejamento</Link>
        </div>
      </header>

      {avisoTopo && (
        <p className="hoje__sucesso" role="status">
          {avisoTopo}
        </p>
      )}

      {consentimentoRevogado && (
        <div className="aviso-servico" role="status">
          <strong>Consentimento LGPD revogado</strong>
          <p className="texto-menor">
            A geração e o recálculo de planos estão pausados. Consulte os detalhes em{" "}
            <Link href="/conta/gerenciar">Gerenciar conta</Link>.
          </p>
        </div>
      )}

      {erroGeral !== undefined && (
        <AvisoErro
          titulo="Alguns dados do dia não puderam ser carregados"
          erro={erroGeral}
          mensagem="Tente atualizar a página para sincronizar seu planejamento."
          tentarNovamente={() => { void carregarDados(); }}
          desabilitarTentativa={carregando}
        />
      )}

      <div className="hoje__grade">
        <div className="hoje__coluna">
          <section className="hoje__cartao" aria-labelledby="hoje-sessoes" aria-busy={carregando}>
            <h2 id="hoje-sessoes">
              {mostrandoSemana ? "Próximas sessões do plano" : "Sessões de hoje"}
            </h2>

            {carregando ? (
              <p role="status">Carregando sessões confirmadas…</p>
            ) : !plano || blocosSemana.length === 0 ? (
              <>
                <p className="secundario">Você ainda não tem um plano semanal confirmado.</p>
                <div className="acoes">
                  <Link className="botao botao--principal" href="/plano">Gerar plano da semana</Link>
                  <Link className="botao" href="/materiais">Gerenciar materiais</Link>
                </div>
              </>
            ) : (
              <>
                {mostrandoSemana && blocosVisiveis.length === 0 && (
                  <p className="secundario">
                    Não há mais sessões até o fim desta semana. <Link href="/plano">Planejar a próxima semana</Link>
                  </p>
                )}
                {mostrandoSemana && blocosVisiveis.length > 0 && (
                  <p className="texto-menor secundario">
                    Nenhuma sessão agendada exatamente para hoje ({dataCurta(hojeIso)}). Exibindo as próximas sessões do plano da semana de {dataCurta(plano.semana_inicio)}:
                  </p>
                )}

                {avisoSessao && <p className="hoje__sucesso" role="status">{avisoSessao}</p>}

                {erroSessao !== undefined && (
                  <AvisoErro
                    titulo="Não foi possível concluir a sessão"
                    erro={erroSessao}
                    mensagem="Tente novamente em instantes."
                  />
                )}

                {bloqueioAdiamento && (
                  <EstadoBloqueio
                    frase={bloqueioAdiamento.mensagem}
                    causa={causaDoBloqueio(bloqueioAdiamento.categoria, "pedido")}
                  />
                )}

                {erroAdiamento !== undefined && (
                  <AvisoErro
                    titulo="Não foi possível calcular o adiamento"
                    erro={erroAdiamento}
                    mensagem="Seu plano atual continua inalterado."
                  />
                )}

                {propostaAdiamento && (
                  <div className="hoje__adiamento" role="region" aria-label="Confirmação de adiamento">
                    <strong>
                      Proposta de adiamento{blocoAdiado ? ` (${blocoAdiado.disciplina})` : ""}
                    </strong>
                    <p className="texto-menor">
                      Nada foi alterado ainda. Confirme abaixo se quiser aplicar esta redistribuição ao plano salvo.
                    </p>
                    {propostaAdiamento.mudancas.length > 0 && (
                      <ul>
                        {propostaAdiamento.mudancas.map((mudanca, indice) => (
                          <li key={indice}>{mudanca}</li>
                        ))}
                      </ul>
                    )}
                    {!podeConfirmarPlano(propostaAdiamento.plano) && (
                      <p className="texto-menor">
                        A proposta automática possui violações e não pode ser aplicada. Seu plano atual permanece ativo.
                      </p>
                    )}
                    <div className="acoes">
                      <button
                        type="button"
                        className="botao botao--principal"
                        disabled={confirmandoAdiamento || !podeConfirmarPlano(propostaAdiamento.plano)}
                        onClick={() => { void handleConfirmarAdiamento(); }}
                      >
                        {confirmandoAdiamento ? "Salvando ajuste…" : "Confirmar adiamento"}
                      </button>
                      <button
                        type="button"
                        className="botao"
                        disabled={confirmandoAdiamento}
                        onClick={() => {
                          setPropostaAdiamento(null);
                          setBlocoAdiado(null);
                          setAvisoSessao("Adiamento descartado. Seu plano original foi mantido.");
                        }}
                      >
                        Manter plano atual
                      </button>
                    </div>
                  </div>
                )}

                <ul className="hoje__lista">
                  {blocosVisiveis.map((bloco) => {
                    const concluida = blocoConcluido(bloco, historico);
                    const duracao = minutosDoBloco(bloco);
                    return (
                      <li
                        key={bloco.id}
                        className={concluida ? "hoje__sessao hoje__sessao--concluida" : "hoje__sessao"}
                      >
                        <div className="hoje__sessao-topo">
                          <strong>{bloco.disciplina}</strong>
                          <span className={concluida ? "hoje__selo hoje__selo--ok" : "hoje__selo"}>
                            {concluida ? "Concluída" : "Pendente"}
                          </span>
                        </div>
                        <p className="texto-menor secundario">
                          {mostrandoSemana ? `${dataCurta(bloco.dia)} · ` : ""}
                          {bloco.inicio.slice(0, 5)}–{bloco.fim.slice(0, 5)} ({formatarMinutos(duracao)})
                          {bloco.tecnica ? ` · ${bloco.tecnica}` : ""}
                        </p>
                        {!concluida && (
                          <div className="acoes">
                            <button
                              type="button"
                              className="botao botao--principal"
                              disabled={concluindoId !== null || adiandoId !== null}
                              onClick={() => { void handleConcluir(bloco); }}
                            >
                              {concluindoId === bloco.id ? "Salvando…" : "Concluir"}
                            </button>
                            <button
                              type="button"
                              className="botao"
                              disabled={concluindoId !== null || adiandoId !== null || consentimentoRevogado}
                              onClick={() => { void handleAdiar(bloco); }}
                            >
                              {adiandoId === bloco.id ? "Calculando…" : "Adiar"}
                            </button>
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </>
            )}
          </section>

          <section className="hoje__cartao" aria-labelledby="hoje-checkin-rapido" aria-busy={salvandoRapido}>
            <h2 id="hoje-checkin-rapido">Como você está agora?</h2>
            <p className="texto-menor secundario">
              {ultimoCheckin
                ? `Selecione sua energia agora (mantendo ${ultimoCheckin.checkin.horas_sono.toLocaleString("pt-BR")} h de sono e estresse ${ultimoCheckin.checkin.estresse}/5 do último check-in) ou abra o formulário completo.`
                : "Faça seu primeiro check-in completo para informar energia, estresse e horas de sono."}
            </p>

            <div className="hoje__energia" role="group" aria-label="Nível de energia agora">
              {NIVEIS_ENERGIA.map(({ valor, rotulo }) => (
                <button
                  key={valor}
                  type="button"
                  className="hoje__energia-btn"
                  aria-pressed={energiaRapida === valor}
                  disabled={salvandoRapido}
                  onClick={() => { void handleCheckinRapido(valor); }}
                >
                  <strong>{valor}</strong>
                  <span>{rotulo}</span>
                </button>
              ))}
            </div>

            {avisoRapido && <p className="hoje__sucesso" role="status">{avisoRapido}</p>}

            {erroRapido !== undefined && (
              <AvisoErro
                titulo="Não foi possível registrar o check-in rápido"
                erro={erroRapido}
                mensagem="Tente novamente ou use a tela completa de check-in."
              />
            )}

            <div className="acoes">
              <Link className="botao" href="/check-in">
                {ultimoCheckin ? "Abrir check-in completo (ou por voz)" : "Fazer primeiro check-in"}
              </Link>
            </div>
          </section>
        </div>

        <aside className="hoje__coluna" aria-label="Resumo semanal e prazos">
          <section className="hoje__cartao hoje__cartao--destaque" aria-labelledby="hoje-ciclo">
            <h2 id="hoje-ciclo">Ciclo da semana</h2>
            <dl className="hoje__metricas">
              <div>
                <dt>Sessões concluídas</dt>
                <dd>
                  {progressoCiclo.concluidasSessoes}/{progressoCiclo.totalSessoes}
                </dd>
              </div>
              <div>
                <dt>Progresso</dt>
                <dd>{progressoCiclo.percentual}%</dd>
              </div>
              <div>
                <dt>Tempo estudado</dt>
                <dd>{formatarMinutos(progressoCiclo.minutosEstudados)}</dd>
              </div>
            </dl>
            <progress
              className="hoje__progresso"
              aria-label="Progresso do ciclo semanal"
              max={Math.max(1, progressoCiclo.totalSessoes)}
              value={progressoCiclo.concluidasSessoes}
            />
            <p className="texto-menor secundario">
              {progressoCiclo.totalSessoes > 0
                ? `Meta planejada da semana: ${formatarMinutos(progressoCiclo.minutosPlanejados)}.`
                : "Confirme um plano semanal para acompanhar o progresso do ciclo."}
            </p>
          </section>

          <section className="hoje__cartao" aria-labelledby="hoje-calendario">
            <div className="hoje__calendario-cab">
              <h2 id="hoje-calendario">{rotuloMes}</h2>
              <span className="texto-micro secundario">Prazos e sessões</span>
            </div>
            <div className="hoje__calendario-grade" role="grid" aria-label={`Calendário de ${rotuloMes}`}>
              {DIAS_SEMANA.map((sigla) => (
                <span key={sigla} className="hoje__calendario-semana" role="columnheader">
                  {sigla}
                </span>
              ))}
              {celulas.map((celula, indice) => {
                if (!celula) return <span key={`vazio-${indice}`} aria-hidden="true" />;
                const temPrazo = mapaPrazosPorDia.has(celula.iso);
                const temSessao = diasComSessao.has(celula.iso);
                const ehHoje = celula.iso === hojeIso;
                const selecionado = diaSelecionado === celula.iso;
                const classes = [
                  "hoje__dia",
                  temPrazo ? "hoje__dia--prazo hoje__dia--interativo" : "",
                  temSessao ? "hoje__dia--sessao" : "",
                  ehHoje ? "hoje__dia--hoje" : "",
                  selecionado ? "hoje__dia--selecionado" : "",
                ]
                  .filter(Boolean)
                  .join(" ");

                return (
                  <button
                    key={celula.iso}
                    type="button"
                    className={classes}
                    aria-label={`${dataCurta(celula.iso)}${ehHoje ? ", hoje" : ""}${temPrazo ? ", possui prazo" : ""}${temSessao ? ", possui sessão planejada" : ""}`}
                    onClick={() => setDiaSelecionado((atual) => (atual === celula.iso ? null : temPrazo ? celula.iso : null))}
                  >
                    {celula.numero}
                    {(temPrazo || temSessao) && <span className="hoje__ponto" aria-hidden="true" />}
                  </button>
                );
              })}
            </div>
            {diaSelecionado && prazosDiaSelecionado.length > 0 && (
              <div className="texto-menor">
                <strong>Prazos em {dataCurta(diaSelecionado)}:</strong>
                <ul>
                  {prazosDiaSelecionado.map((item) => (
                    <li key={`${item.origem}-${item.id}`}>
                      {item.titulo}
                      {item.disciplina ? ` (${item.disciplina})` : ""}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>

          <section className="hoje__cartao" aria-labelledby="hoje-prazos">
            <h2 id="hoje-prazos">Próximos 7 dias</h2>
            {carregando ? (
              <p role="status">Carregando prazos…</p>
            ) : prazos7Dias.length === 0 ? (
              <p className="secundario">Nenhum prazo nos próximos 7 dias.</p>
            ) : (
              <ul className="hoje__lista">
                {prazos7Dias.map((item) => (
                  <li key={`${item.origem}-${item.id}`} className="hoje__prazo-item">
                    <div>
                      <strong>{item.titulo}</strong>
                      <p className="texto-micro secundario">
                        {item.disciplina ? `${item.disciplina} · ` : ""}
                        {dataCurta(item.prazo)}
                      </p>
                    </div>
                    <span className={item.dias_restantes <= 2 ? "hoje__selo hoje__selo--urgente" : "hoje__selo"}>
                      {textoDiasRestantes(item.dias_restantes)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </aside>
      </div>
    </main>
  );
}
