"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiError, ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { BloqueioError } from "@/lib/veredito";
import { listarCompromissos, type Compromisso } from "@/modules/compromissos/service";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { EstadoBloqueio, causaDoBloqueio } from "@/modules/fluxo/components/EstadoBloqueio";
import {
  carregarPlano,
  confirmarPlano,
  listarHistoricoSessoes,
  listarPrazosProximos,
  obterPlanoConfirmadoAtual,
  obterStatusAgendaEscrita,
  obterUltimoCheckin,
  podeConfirmarPlano,
  recalcularPlano,
} from "@/modules/fluxo/service";
import type {
  AgendaEscritaStatus,
  BlocoEstudo,
  ConfirmacaoPlanoPayload,
  ConfirmacaoPlanoResposta,
  Material,
  PlanoResposta,
  PrazoItem,
  PropostaGrade,
  RegistroHistoricoEstudo,
  UltimoCheckIn,
} from "@/modules/fluxo/types";
import { listarMateriais } from "@/modules/materiais/service";
import { consultarPerfil, type PerfilSalvo } from "@/modules/onboarding/service";

import { numerarCitacoes } from "@/modules/assistente/referencias";

import { fontesCitadas } from "../fontes";
import { Markdown } from "../Markdown";
import { blocoConcluido } from "../ocorrencia";
import { descreverProcessamentoPlano } from "../processamento";
import { gerarIdRequisicao } from "@/lib/gerarIdRequisicao";
import { lerPropostaPendente, limparPropostaPendente, salvarPropostaPendente } from "../propostaPendente";
import { deslocar, segundaDaSemana } from "../semana";
import { atualizarMeta, criarMeta, listarMetas, type MetaEstudo } from "../service";
import "./plano-semanal.css";

const dataDia = new Intl.DateTimeFormat("pt-BR", {
  weekday: "short",
  day: "numeric",
  month: "numeric",
  timeZone: "UTC",
});

function hojeLocal() {
  const agora = new Date();
  return new Date(Date.UTC(agora.getFullYear(), agora.getMonth(), agora.getDate())).toISOString().slice(0, 10);
}

function rotulo(data: string) {
  return dataDia.format(new Date(data + "T00:00:00Z"));
}

function minutosIntervalo(inicio: string, fim: string): number {
  const [hi, mi] = inicio.split(":").map(Number);
  const [hf, mf] = fim.split(":").map(Number);
  const diff = (hf * 60 + mf) - (hi * 60 + mi);
  return Number.isFinite(diff) && diff > 0 ? diff : 0;
}

function formatarHoras(horas: number): string {
  return `${horas.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} h`;
}

type ItemGrade =
  | { tipo: "estudo"; inicio: string; fim: string; bloco: BlocoEstudo; concluido: boolean }
  | { tipo: "compromisso"; inicio: string; fim: string; compromisso: Compromisso };

function Grade({
  semanaInicio,
  grade,
  compromissos,
  materiais,
  historico,
  aoAbrirMotivo,
}: {
  semanaInicio: string;
  grade: PropostaGrade | undefined;
  compromissos: Compromisso[];
  materiais: Material[];
  historico: RegistroHistoricoEstudo[];
  aoAbrirMotivo: (bloco: BlocoEstudo) => void;
}) {
  const baseSemana = grade?.semana_inicio ?? semanaInicio;
  const dias = Array.from({ length: 7 }, (_, i) => deslocar(baseSemana, i));
  const titulos = useMemo(() => new Map(materiais.map((material) => [material.id, material.titulo])), [materiais]);

  const itensPorDia = useMemo(() => {
    return dias.map((dia, indiceSemana) => {
      const estudos: ItemGrade[] = (grade?.blocos ?? [])
        .filter((bloco) => bloco.dia === dia)
        .map((bloco) => ({
          tipo: "estudo",
          inicio: bloco.inicio,
          fim: bloco.fim,
          bloco,
          concluido: blocoConcluido(bloco, historico),
        }));

      const fixos: ItemGrade[] = compromissos
        .filter((comp) => comp.dias_semana.includes(indiceSemana))
        .map((compromisso) => ({
          tipo: "compromisso",
          inicio: compromisso.inicio,
          fim: compromisso.fim,
          compromisso,
        }));

      const todos = [...estudos, ...fixos].sort((a, b) => a.inicio.localeCompare(b.inicio));
      return { dia, itens: todos };
    });
  }, [dias, grade, compromissos, historico]);

  const densa = itensPorDia.some(({ itens }) => itens.length > 9);

  return (
    <div className="semana-grade" data-densa={densa}>
      {itensPorDia.map(({ dia, itens }) => (
        <section className="semana-dia" key={dia}>
          <h3>
            <time dateTime={dia}>{rotulo(dia)}</time>
          </h3>
          {itens.length === 0 ? (
            <p className="secundario">Sem atividades</p>
          ) : (
            <ul>
              {itens.map((item) =>
                item.tipo === "compromisso" ? (
                  <li key={`comp-${item.compromisso.id}-${dia}`} data-tipo="compromisso">
                    <span>
                      {item.inicio.slice(0, 5)}–{item.fim.slice(0, 5)}
                    </span>
                    <strong>{item.compromisso.titulo}</strong>
                    <span className="secundario">Compromisso fixo</span>
                  </li>
                ) : (
                  <li
                    key={item.bloco.id}
                    data-carga={item.bloco.carga}
                    data-concluido={item.concluido ? "true" : undefined}
                  >
                    <span>
                      {item.inicio.slice(0, 5)}–{item.fim.slice(0, 5)}
                      {item.concluido ? " · Concluída" : ""}
                    </span>
                    <strong>{item.bloco.disciplina}</strong>
                    {titulos.get(item.bloco.material_id) && <span>{titulos.get(item.bloco.material_id)}</span>}
                    <span>
                      {item.bloco.tecnica} · Carga {item.bloco.carga}
                    </span>
                    <button
                      type="button"
                      className="semana-motivo-btn semana-sem-impressao"
                      onClick={() => aoAbrirMotivo(item.bloco)}
                    >
                      Por que este horário?
                    </button>
                  </li>
                ),
              )}
            </ul>
          )}
        </section>
      ))}
    </div>
  );
}

function nomeProvedorAgenda(provedor?: string): string {
  if (provedor === "calendarpit") return "CalendarPit";
  if (provedor === "google_calendar") return "Google Calendar";
  return "agenda externa";
}

function StatusSincronizacaoBanner({
  resultado,
  ocupada,
  aoRecalcular,
}: {
  resultado: ConfirmacaoPlanoResposta;
  ocupada: boolean;
  aoRecalcular: () => void;
}) {
  const status = resultado.sincronizacao_status ?? "nao_solicitada";
  const provedor = nomeProvedorAgenda(resultado.sincronizacao_provedor);

  if (status === "sincronizado") {
    return (
      <div className="semana-sync-banner semana-sync-banner--ok" role="status">
        <strong>Plano confirmado e sincronizado com {provedor}</strong>
        <p className="texto-menor">
          {resultado.sincronizacao_mensagem ||
            `${resultado.blocos_salvos} bloco(s) salvo(s) no StudyBuddy e ${resultado.acoes_aprovadas ?? resultado.blocos_salvos} ação(ões) sincronizada(s) na agenda.`}
        </p>
      </div>
    );
  }

  if (status === "conflito_versao") {
    return (
      <div className="semana-sync-banner semana-sync-banner--alerta" role="alert">
        <strong>Plano salvo no StudyBuddy — conflito de versão na agenda ({provedor})</strong>
        <p className="texto-menor">
          {resultado.sincronizacao_mensagem ||
            "A agenda externa mudou após a prévia. Nenhum evento foi sobrescrito. Recalcule para atualizar a prévia antes de sincronizar."}
        </p>
        <div className="acoes">
          <button type="button" className="botao" disabled={ocupada} onClick={aoRecalcular}>
            Recalcular com agenda atualizada
          </button>
        </div>
      </div>
    );
  }

  if (status === "falha_parcial") {
    return (
      <div className="semana-sync-banner semana-sync-banner--alerta" role="alert">
        <strong>Plano salvo no StudyBuddy — falha parcial na sincronização ({provedor})</strong>
        <p className="texto-menor">
          {resultado.sincronizacao_mensagem ||
            "Seu plano local foi salvo, mas apenas parte dos blocos foi escrita na agenda. Recalcule antes de tentar sincronizar novamente."}
        </p>
        <div className="acoes">
          <button type="button" className="botao" disabled={ocupada} onClick={aoRecalcular}>
            Recalcular e atualizar prévia
          </button>
        </div>
      </div>
    );
  }

  if (status === "erro") {
    return (
      <div className="semana-sync-banner semana-sync-banner--alerta" role="alert">
        <strong>Plano salvo no StudyBuddy — erro ao sincronizar com {provedor}</strong>
        <p className="texto-menor">
          {resultado.sincronizacao_mensagem ||
            "Seu plano semanal continua salvo normalmente no StudyBuddy e disponível para impressão A4."}
        </p>
      </div>
    );
  }

  return (
    <div className="semana-sync-banner semana-sync-banner--info" role="status">
      <strong>Plano confirmado e salvo no StudyBuddy</strong>
      <p className="texto-menor">
        {resultado.blocos_salvos} bloco(s) salvo(s) apenas no produto (sincronização com agenda externa não solicitada).
      </p>
    </div>
  );
}

function Semana({
  inicio,
  atual,
  modoRevisao,
  materiais,
  compromissos,
  perfil,
  ultimoCheckin,
  metas,
  prazos,
  agendaEscrita,
  ocupada,
  setOcupada,
  aoAtualizarMeta,
  resultadoConfirmacao,
  setResultadoConfirmacao,
  aoSairRevisao,
}: {
  inicio: string;
  atual: string;
  modoRevisao: boolean;
  materiais: Material[];
  compromissos: Compromisso[];
  perfil: PerfilSalvo | null;
  ultimoCheckin: UltimoCheckIn | null;
  metas: MetaEstudo[];
  prazos: PrazoItem[];
  agendaEscrita: AgendaEscritaStatus | null;
  ocupada: boolean;
  setOcupada: (valor: boolean) => void;
  aoAtualizarMeta: (disciplina: string, delta: number, metaExistente?: MetaEstudo, baseHoras?: number) => Promise<void>;
  resultadoConfirmacao: ConfirmacaoPlanoResposta | undefined;
  setResultadoConfirmacao: (valor: ConfirmacaoPlanoResposta | undefined) => void;
  aoSairRevisao: () => void;
}) {
  const router = useRouter();
  const [salvo, setSalvo] = useState<PropostaGrade>();
  const [proposta, setProposta] = useState<PlanoResposta>();
  const [mudancas, setMudancas] = useState<string[]>();
  const [historico, setHistorico] = useState<RegistroHistoricoEstudo[]>([]);
  const [consulta, setConsulta] = useState<"carregando" | "pronta" | "erro">("carregando");
  const [erroConsulta, setErroConsulta] = useState<unknown>();
  const [tentativa, setTentativa] = useState(0);
  const [acao, setAcao] = useState("");
  const [erro, setErro] = useState<unknown>();
  const [mensagemPadraoErro, setMensagemPadraoErro] = useState("");
  const [bloqueio, setBloqueio] = useState<BloqueioError>();
  const [aviso, setAviso] = useState("");
  const [sincronizarAgenda, setSincronizarAgenda] = useState(false);
  const [perdidas, setPerdidas] = useState<string[]>([]);
  const [blocoMotivo, setBlocoMotivo] = useState<BlocoEstudo | null>(null);
  const [salvandoMeta, setSalvandoMeta] = useState<string | null>(null);
  const [erroMeta, setErroMeta] = useState<unknown>();

  const dialogoMotivo = useRef<HTMLDialogElement>(null);
  const executando = useRef(false);
  const controleAcao = useRef<AbortController | null>(null);

  useEffect(() => {
    if (blocoMotivo && dialogoMotivo.current && !dialogoMotivo.current.open) {
      dialogoMotivo.current.showModal();
    }
  }, [blocoMotivo]);

  useEffect(() => {
    const controle = new AbortController();
    setConsulta("carregando");
    setErroConsulta(undefined);

    void (async () => {
      try {
        const [resPlano, resHistorico] = await Promise.allSettled([
          obterPlanoConfirmadoAtual(inicio, controle.signal),
          listarHistoricoSessoes(inicio, controle.signal),
        ]);
        if (controle.signal.aborted) return;

        if (resPlano.status === "fulfilled") {
          setSalvo(resPlano.value?.proposta);
        } else if (!ehCancelamento(resPlano.reason)) {
          throw resPlano.reason;
        }

        if (resHistorico.status === "fulfilled") {
          setHistorico(resHistorico.value);
        }

        if (modoRevisao) {
          const pendente = lerPropostaPendente();
          if (pendente?.plano) {
            setProposta(pendente.plano);
            setMudancas(pendente.mudancas);
          } else {
            const gerada = await carregarPlano(inicio, controle.signal);
            if (!controle.signal.aborted) {
              setProposta(gerada);
              salvarPropostaPendente({ plano: gerada, origem: "plano" });
            }
          }
        }

        if (!controle.signal.aborted) {
          setErroConsulta(undefined);
          setConsulta("pronta");
        }
      } catch (falha: unknown) {
        if (controle.signal.aborted || ehCancelamento(falha)) return;
        if (falha instanceof BloqueioError) {
          setBloqueio(falha);
          setConsulta("pronta");
        } else {
          setErroConsulta(falha);
          setConsulta("erro");
        }
      }
    })();

    return () => {
      controle.abort();
      controleAcao.current?.abort();
    };
  }, [inicio, tentativa, modoRevisao]);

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
        setResultadoConfirmacao(undefined);
        const revisao = await recalcularPlano(motivo, motivo === "checkin" ? [] : perdidas, inicio, signal);
        if (!revisao.plano_atual) throw new Error();
        setSalvo(revisao.plano_atual);
        setProposta(revisao.plano);
        setMudancas(revisao.mudancas);
        setPerdidas([]);
        setSincronizarAgenda(false);
        salvarPropostaPendente({ plano: revisao.plano, mudancas: revisao.mudancas, origem: "recalculo" });
      },
      "Não foi possível recalcular. O plano confirmado continua valendo.",
      true,
    );
  }

  function confirmarPropostaAtual() {
    return executar(
      "Confirmando plano…",
      async () => {
        if (!proposta?.proposta) return;
        const desejaSincronizar = Boolean(agendaEscrita?.escrita_conectada && sincronizarAgenda);
        const carga: ConfirmacaoPlanoPayload = desejaSincronizar
          ? {
              proposta: proposta.proposta,
              sincronizar_agenda: true,
              aprovacao_humana_explicita: true,
              client_request_id: gerarIdRequisicao(),
              previa_agenda_id: proposta.previa_agenda_id ?? undefined,
              digest_agenda: proposta.digest_agenda ?? undefined,
            }
          : {
              proposta: proposta.proposta,
              sincronizar_agenda: false,
              aprovacao_humana_explicita: false,
              client_request_id: gerarIdRequisicao(),
            };
        const resultado = await confirmarPlano(carga);
        if (!resultado.confirmado) throw new Error("Plano não confirmado");
        limparPropostaPendente();
        if (modoRevisao && !desejaSincronizar) {
          router.push("/hoje?plano=confirmado");
          return;
        }
        if (modoRevisao) {
          aoSairRevisao();
        }
        // O servidor mantém as sessões dos dias que já passaram: relê o plano como ficou gravado
        const gravado = MODO === "real" ? await obterPlanoConfirmadoAtual(inicio).catch(() => null) : null;
        setSalvo(gravado?.proposta ?? proposta.proposta);
        setProposta(undefined);
        setMudancas(undefined);
        setSincronizarAgenda(false);
        setResultadoConfirmacao(resultado);
      },
      "Não foi possível confirmar o plano. A proposta continua disponível para tentar novamente.",
    );
  }

  const grade = proposta?.proposta ?? salvo;
  const sessoesAnteriores = salvo?.blocos.filter((bloco) => bloco.dia < hojeLocal()) ?? [];
  const titulos = useMemo(() => new Map(materiais.map((material) => [material.id, material.titulo])), [materiais]);
  const minutosPlanejados = grade?.blocos.reduce((soma, bloco) => soma + bloco.foco_min, 0) ?? 0;
  const sessoesConcluidas = grade ? grade.blocos.filter((b) => blocoConcluido(b, historico)).length : 0;
  const minutosEstudados = historico.filter((h) => h.concluido).reduce((acc, h) => acc + h.minutos_estudados, 0);
  const estado = proposta?.proposta
    ? modoRevisao
      ? "Revisão da proposta"
      : mudancas
        ? "Proposta de ajuste"
        : "Proposta de plano"
    : "Plano confirmado";
  const citadas = fontesCitadas(proposta);
  const semanaPassada = MODO === "real" && inicio < atual;
  const semSessoes = !!proposta?.proposta && proposta.aprovado !== false && proposta.proposta.blocos.length === 0;
  const processamento = descreverProcessamentoPlano(proposta, MODO);

  const materiasDaSemana = useMemo(() => {
    type MateriaSemana = {
      disciplina: string;
      horasPlanejadas: number;
      horasEstudadas: number;
      meta?: MetaEstudo;
    };
    const mapa = new Map<string, MateriaSemana>();

    const garantir = (nome: string): MateriaSemana => {
      const limpo = nome.trim();
      const chave = limpo.toLocaleLowerCase("pt-BR");
      const atualItem = mapa.get(chave);
      if (atualItem) return atualItem;
      const novo: MateriaSemana = { disciplina: limpo, horasPlanejadas: 0, horasEstudadas: 0 };
      mapa.set(chave, novo);
      return novo;
    };

    for (const m of materiais) {
      if (m.disciplina.trim()) garantir(m.disciplina);
    }
    for (const b of grade?.blocos ?? []) {
      if (b.disciplina.trim()) {
        const entrada = garantir(b.disciplina);
        entrada.horasPlanejadas += minutosIntervalo(b.inicio, b.fim) / 60;
      }
    }
    const materialDisciplina = new Map(materiais.map((m) => [m.id, m.disciplina]));
    for (const h of historico) {
      if (!h.concluido) continue;
      const disc = materialDisciplina.get(h.material_id);
      if (disc) {
        const entrada = garantir(disc);
        entrada.horasEstudadas += h.minutos_estudados / 60;
      }
    }
    for (const meta of metas) {
      if (meta.titulo.trim()) {
        const entrada = garantir(meta.titulo);
        entrada.meta = meta;
      }
    }

    return [...mapa.values()].sort((a, b) => a.disciplina.localeCompare(b.disciplina, "pt-BR"));
  }, [materiais, grade, historico, metas]);

  async function ajustarMeta(disciplina: string, delta: number, meta?: MetaEstudo, baseHoras?: number) {
    if (salvandoMeta) return;
    setSalvandoMeta(disciplina);
    setErroMeta(undefined);
    try {
      await aoAtualizarMeta(disciplina, delta, meta, baseHoras);
    } catch (falha) {
      setErroMeta(falha);
    } finally {
      setSalvandoMeta(null);
    }
  }

  function descartarProposta() {
    limparPropostaPendente();
    setProposta(undefined);
    setMudancas(undefined);
    setSincronizarAgenda(false);
    setErro(undefined);
    setBloqueio(undefined);
    if (modoRevisao) {
      aoSairRevisao();
    }
    setAviso(salvo ? "Proposta descartada. Seu plano confirmado foi mantido." : "Proposta descartada.");
  }

  function solicitarAlteracoes() {
    if (proposta) {
      salvarPropostaPendente({ plano: proposta, mudancas, origem: "plano" });
    }
    router.push("/assistente?alterar=1");
  }

  if (consulta === "carregando") return <p role="status">Consultando planejamento…</p>;
  if (consulta === "erro" && !grade) {
    return (
      <AvisoErro
        titulo="Não foi possível consultar o planejamento"
        erro={erroConsulta}
        mensagem="Não foi possível consultar o planejamento."
        tentarNovamente={() => {
          setConsulta("carregando");
          setTentativa((n) => n + 1);
        }}
      />
    );
  }

  const temConteudoGrade = Boolean(grade) || compromissos.length > 0;

  const opcaoSincronizacao =
    agendaEscrita?.escrita_conectada && proposta ? (
      <label className="semana-sync-aceite">
        <input
          type="checkbox"
          checked={sincronizarAgenda}
          disabled={ocupada || !podeConfirmarPlano(proposta)}
          onChange={(evento) => setSincronizarAgenda(evento.currentTarget.checked)}
        />
        <span>
          Sincronizar também na minha agenda ({nomeProvedorAgenda(agendaEscrita.provedor_escrita)}) com minha aprovação explícita
        </span>
      </label>
    ) : null;

  return (
    <>
      {modoRevisao && proposta && (
        <section className="semana-revisao-barra semana-sem-impressao" aria-label="Barra de revisão da proposta">
          <div>
            <strong>Modo revisão de plano</strong>
            <p className="texto-menor">
              Revise os blocos abaixo antes de confirmar. O plano é salvo no StudyBuddy e só será enviado à agenda externa se você marcar a sincronização.
            </p>
            {opcaoSincronizacao}
          </div>
          <div className="acoes">
            <button
              type="button"
              className="botao botao--principal"
              disabled={ocupada || semSessoes || !podeConfirmarPlano(proposta)}
              onClick={() => { void confirmarPropostaAtual(); }}
            >
              Confirmar plano
            </button>
            <button type="button" className="botao" disabled={ocupada} onClick={solicitarAlteracoes}>
              Solicitar alterações
            </button>
            <button type="button" className="botao" disabled={ocupada} onClick={descartarProposta}>
              Cancelar
            </button>
          </div>
        </section>
      )}

      {consulta === "erro" && (
        <AvisoErro
          titulo="Não foi possível atualizar o planejamento — exibindo dados já carregados"
          erro={erroConsulta}
          mensagem="Não foi possível consultar o planejamento."
          tentarNovamente={() => {
            setConsulta("carregando");
            setTentativa((n) => n + 1);
          }}
        />
      )}

      {temConteudoGrade && (
        <section className="semana-cartao" aria-label="Grade semanal">
          <div className="semana-resumo">
            <div>
              <h2>{grade ? estado : "Compromissos da semana"}</h2>
              <p>
                {rotulo(grade?.semana_inicio ?? inicio)} a {rotulo(deslocar(grade?.semana_inicio ?? inicio, 6))}
                {grade && (
                  <>
                    {" · "}
                    {grade.blocos.length} bloco(s) · {minutosPlanejados} min de foco
                    {!proposta && ` · ${sessoesConcluidas}/${grade.blocos.length} concluída(s)`}
                  </>
                )}
                {compromissos.length > 0 && ` · ${compromissos.length} compromisso(s) fixo(s)`}
              </p>
              {perfil && (
                <p className="texto-menor secundario">
                  Sono protegido: {perfil.sono.inicio.slice(0, 5)}–{perfil.sono.fim.slice(0, 5)} · Cronotipo{" "}
                  {perfil.cronotipo}
                </p>
              )}
              {grade?.modo === "reducao_danos" && <p className="texto-menor">Semana com carga reduzida</p>}
            </div>
            <button type="button" className="botao semana-sem-impressao" onClick={() => window.print()}>
              Imprimir semana (A4)
            </button>
          </div>
          <Grade
            semanaInicio={inicio}
            grade={grade}
            compromissos={compromissos}
            materiais={materiais}
            historico={historico}
            aoAbrirMotivo={setBlocoMotivo}
          />
        </section>
      )}

      <div className="semana-paineis semana-sem-impressao">
        <section className="semana-cartao" aria-labelledby="titulo-materias-semana">
          <h2 id="titulo-materias-semana">Matérias da semana</h2>
          <p className="texto-menor secundario">
            Ajuste a meta semanal de horas por matéria. As alterações são salvas automaticamente.
          </p>
          {erroMeta !== undefined && (
            <AvisoErro
              titulo="Não foi possível salvar a meta semanal"
              erro={erroMeta}
              mensagem="Tente novamente em instantes."
            />
          )}
          {materiasDaSemana.length === 0 ? (
            <p className="secundario">
              Nenhuma matéria cadastrada ainda.{" "}
              <Link href="/materiais">Cadastrar materiais</Link>
            </p>
          ) : (
            <ul className="semana-metas-lista">
              {materiasDaSemana.map((item) => {
                const horasMeta = item.meta?.horas_semanais_meta ?? (Math.round(item.horasPlanejadas * 2) / 2 || 2);
                const salvandoEsta = salvandoMeta === item.disciplina;
                return (
                  <li key={item.disciplina} className="semana-meta-item">
                    <div>
                      <strong>{item.disciplina}</strong>
                      <p className="texto-menor secundario">
                        Planejado: {formatarHoras(item.horasPlanejadas)} · Estudado: {formatarHoras(item.horasEstudadas)}
                      </p>
                    </div>
                    <div className="semana-meta-controle">
                      <button
                        type="button"
                        className="botao semana-meta-btn"
                        aria-label={`Diminuir meta semanal de ${item.disciplina}`}
                        disabled={salvandoEsta || horasMeta <= 0.5}
                        onClick={() => { void ajustarMeta(item.disciplina, -0.5, item.meta, horasMeta); }}
                      >
                        −
                      </button>
                      <span className="semana-meta-valor" role="status">
                        {formatarHoras(horasMeta)}/sem
                      </span>
                      <button
                        type="button"
                        className="botao semana-meta-btn"
                        aria-label={`Aumentar meta semanal de ${item.disciplina}`}
                        disabled={salvandoEsta || horasMeta >= 80}
                        onClick={() => { void ajustarMeta(item.disciplina, 0.5, item.meta, horasMeta); }}
                      >
                        +
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <div className="semana-paineis-col">
          <section className="semana-cartao" aria-labelledby="titulo-fontes-semana">
            <h2 id="titulo-fontes-semana">Contexto e progresso real</h2>
            <dl className="semana-dl">
              <div>
                <dt>Sono protegido</dt>
                <dd>
                  {perfil
                    ? `${perfil.sono.inicio.slice(0, 5)}–${perfil.sono.fim.slice(0, 5)} (${perfil.cronotipo})`
                    : "Não configurado"}
                </dd>
              </div>
              <div>
                <dt>Progresso na semana</dt>
                <dd>
                  {grade
                    ? `${sessoesConcluidas}/${grade.blocos.length} sessões (${Math.round(minutosEstudados / 60 * 10) / 10} h estudadas)`
                    : `${Math.round(minutosEstudados / 60 * 10) / 10} h estudadas`}
                </dd>
              </div>
              <div>
                <dt>Materiais no acervo</dt>
                <dd>{materiais.length}</dd>
              </div>
              <div>
                <dt>Último check-in</dt>
                <dd>
                  {ultimoCheckin
                    ? `Energia ${ultimoCheckin.checkin.energia}/5 · Estresse ${ultimoCheckin.checkin.estresse}/5 · Sono ${ultimoCheckin.checkin.horas_sono}h`
                    : "Nenhum registrado"}
                </dd>
              </div>
            </dl>
          </section>

          <section className="semana-cartao" aria-labelledby="titulo-provas-semana">
            <h2 id="titulo-provas-semana">Próximas provas e prazos</h2>
            {prazos.length === 0 ? (
              <p className="secundario">Nenhum prazo próximo cadastrado.</p>
            ) : (
              <ul className="semana-prazos-lista">
                {prazos.slice(0, 6).map((prazo) => (
                  <li key={`${prazo.origem}-${prazo.id}`}>
                    <strong>{prazo.titulo}</strong>
                    <span className="texto-menor secundario">
                      {prazo.disciplina ? `${prazo.disciplina} · ` : ""}
                      {rotulo(prazo.prazo)} ({prazo.dias_restantes === 0 ? "Hoje" : prazo.dias_restantes === 1 ? "Amanhã" : `em ${prazo.dias_restantes} dias`})
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>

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
              <button
                type="button"
                className="botao botao--principal"
                disabled={ocupada}
                onClick={() =>
                  executar(
                    "Gerando proposta…",
                    async (signal) => {
                      setResultadoConfirmacao(undefined);
                      const gerada = await carregarPlano(inicio, signal);
                      setProposta(gerada);
                      setSincronizarAgenda(false);
                      salvarPropostaPendente({ plano: gerada, origem: "plano" });
                    },
                    "Não foi possível gerar o plano. Confira sua conexão e a disponibilidade dos serviços e tente novamente.",
                    true,
                  )
                }
              >
                Gerar plano
              </button>
              {ocupada && controleAcao.current && (
                <button className="botao" type="button" onClick={cancelarAcao}>
                  Cancelar
                </button>
              )}
            </div>}
          </>
        )}

        {mudancas && mudancas.length > 0 && (
          <section>
            <h2>O que mudou</h2>
            <p>Seu plano confirmado continua valendo até você aceitar esta proposta.</p>
            <ul>
              {mudancas.map((mudanca, indice) => (
                <li key={indice}>{mudanca}</li>
              ))}
            </ul>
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
          <section>
            <h2>Ficaram fora da grade</h2>
            <ul>
              {grade.fora_da_grade.map((id) => (
                <li key={id}>{titulos.get(id) ?? "Material indisponível"}</li>
              ))}
            </ul>
          </section>
        )}

        {proposta && !podeConfirmarPlano(proposta) && (
          <section className="falha falha--bloco" role="alert">
            <p className="falha__mensagem">
              A proposta não passou pela validação ou o serviço não retornou uma grade viável.
            </p>
            {proposta.validacao?.violacoes.map((violacao, indice) => (
              <p key={indice} className="falha__mensagem">
                {violacao.mensagem}
              </p>
            ))}
          </section>
        )}

        {(salvo || proposta) && !modoRevisao && (
          <div className="semana-confirmar-bloco">
            {proposta && opcaoSincronizacao}
            <div className="acoes">
              {proposta ? (
                <>
                  <button
                    type="button"
                    className="botao botao--principal"
                    disabled={ocupada || semSessoes || !podeConfirmarPlano(proposta)}
                    onClick={() => { void confirmarPropostaAtual(); }}
                  >
                    Confirmar plano
                  </button>
                  <button type="button" className="botao" disabled={ocupada} onClick={solicitarAlteracoes}>
                    Solicitar alterações
                  </button>
                  <button type="button" className="botao" disabled={ocupada} onClick={descartarProposta}>
                    {salvo ? "Cancelar" : "Descartar proposta"}
                  </button>
                </>
              ) : (
              !semanaPassada && (
                <>
                  <button type="button" className="botao" disabled={ocupada} onClick={() => solicitarRecalculo("checkin")}>
                    Recalcular com o último check-in
                  </button>
                  {ocupada && controleAcao.current && (
                    <button className="botao" type="button" onClick={cancelarAcao}>
                      Cancelar
                    </button>
                  )}
                </>
              )
            )}
            </div>
          </div>
        )}

        {inicio === atual && !proposta && sessoesAnteriores.length > 0 && (
          <details>
            <summary>Redistribuir sessões não cumpridas</summary>
            <fieldset disabled={ocupada}>
              <legend>Selecione as sessões não cumpridas</legend>
              <ul className="lista-simples">
                {sessoesAnteriores.map((bloco) => (
                  <li key={bloco.id}>
                    <label>
                      <input
                        type="checkbox"
                        checked={perdidas.includes(bloco.id)}
                        onChange={(evento) => {
                          const marcada = evento.currentTarget.checked;
                          setPerdidas((lista) =>
                            marcada ? [...lista, bloco.id] : lista.filter((id) => id !== bloco.id),
                          );
                        }}
                      />{" "}
                      {rotulo(bloco.dia)} · {bloco.inicio.slice(0, 5)} · {bloco.disciplina}
                    </label>
                  </li>
                ))}
              </ul>
              <button
                type="button"
                className="botao"
                disabled={perdidas.length === 0}
                onClick={() => solicitarRecalculo("sessoes_nao_cumpridas")}
              >
                Propor redistribuição
              </button>
            </fieldset>
          </details>
        )}

        {acao && <p role="status">{acao}</p>}
        {resultadoConfirmacao && (
          <StatusSincronizacaoBanner
            resultado={resultadoConfirmacao}
            ocupada={ocupada}
            aoRecalcular={() => { void solicitarRecalculo("checkin"); }}
          />
        )}
        {aviso && <p role="status">{aviso}</p>}
        {erro !== undefined && (
          <AvisoErro
            erro={erro}
            mensagem={mensagemPadraoErro || "Não foi possível concluir a operação no planejamento."}
          />
        )}
        {bloqueio && <EstadoBloqueio frase={bloqueio.mensagem} causa={causaDoBloqueio(bloqueio.categoria, "pedido")} />}
      </div>

      {blocoMotivo && (
        <dialog
          ref={dialogoMotivo}
          className="semana-dialogo semana-sem-impressao"
          aria-labelledby="titulo-motivo-horario"
          onClose={() => setBlocoMotivo(null)}
        >
          <div className="semana-dialogo__corpo">
            <h2 id="titulo-motivo-horario">Por que este horário?</h2>
            <p>
              <strong>{blocoMotivo.disciplina}</strong>
              {titulos.get(blocoMotivo.material_id) ? ` — ${titulos.get(blocoMotivo.material_id)}` : ""}
            </p>
            <p className="texto-menor secundario">
              {rotulo(blocoMotivo.dia)} · {blocoMotivo.inicio.slice(0, 5)}–{blocoMotivo.fim.slice(0, 5)} ·{" "}
              {blocoMotivo.tecnica} ({blocoMotivo.foco_min} min foco / {blocoMotivo.pausa_min} min pausa) · Carga{" "}
              {blocoMotivo.carga}
            </p>
            <p>
              {(blocoMotivo.justificativa && numerarCitacoes(blocoMotivo.justificativa, blocoMotivo.fontes ?? [])) ||
                (perfil
                  ? `Alocado fora da sua janela de sono protegida (${perfil.sono.inicio.slice(0, 5)}–${perfil.sono.fim.slice(0, 5)}) e dos seus compromissos fixos, respeitando seu cronotipo ${perfil.cronotipo}.`
                  : "Alocado respeitando sua janela disponível, carga cognitiva e intervalos de pausa.")}
            </p>
            {blocoMotivo.fontes && blocoMotivo.fontes.length > 0 && (
              <div>
                <strong>Fontes utilizadas</strong>
                <ol className="semana-fontes-lista">
                  {blocoMotivo.fontes.map((fonte, idx) => (
                    <li key={idx}>{fonte}</li>
                  ))}
                </ol>
              </div>
            )}
            <div className="acoes">
              <button type="button" className="botao botao--principal" onClick={() => dialogoMotivo.current?.close()}>
                Fechar
              </button>
            </div>
          </div>
        </dialog>
      )}
    </>
  );
}

export function PlanoSemana() {
  const router = useRouter();
  const [atual] = useState(() => segundaDaSemana(hojeLocal()));
  const [inicio, setInicio] = useState(atual);
  const [resultadoConfirmacao, setResultadoConfirmacao] = useState<ConfirmacaoPlanoResposta>();
  const [modoRevisao, setModoRevisao] = useState(false);
  const [ocupada, setOcupada] = useState(false);

  const [materiais, setMateriais] = useState<Material[]>([]);
  const [compromissos, setCompromissos] = useState<Compromisso[]>([]);
  const [perfil, setPerfil] = useState<PerfilSalvo | null>(null);
  const [ultimoCheckin, setUltimoCheckin] = useState<UltimoCheckIn | null>(null);
  const [metas, setMetas] = useState<MetaEstudo[]>([]);
  const [prazos, setPrazos] = useState<PrazoItem[]>([]);
  const [agendaEscrita, setAgendaEscrita] = useState<AgendaEscritaStatus | null>(null);

  useEffect(() => {
    setResultadoConfirmacao(undefined);
  }, [inicio]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("revisao") === "1") {
      setModoRevisao(true);
    }

    const controle = new AbortController();
    Promise.allSettled([
      listarMateriais(controle.signal),
      listarCompromissos(controle.signal),
      consultarPerfil(controle.signal).catch((falha: unknown) => {
        if (falha instanceof ApiError && falha.status === 404) return null;
        throw falha;
      }),
      obterUltimoCheckin(controle.signal).catch((falha: unknown) => {
        if (falha instanceof ApiError && falha.status === 404) return null;
        throw falha;
      }),
      listarMetas(controle.signal),
      listarPrazosProximos(31, controle.signal),
      obterStatusAgendaEscrita(controle.signal).catch(() => null),
    ]).then(([resMat, resComp, resPerfil, resCheckin, resMetas, resPrazos, resEscrita]) => {
      if (controle.signal.aborted) return;
      if (resMat.status === "fulfilled") setMateriais(resMat.value);
      if (resComp.status === "fulfilled") setCompromissos(resComp.value);
      if (resPerfil.status === "fulfilled") setPerfil(resPerfil.value);
      if (resCheckin.status === "fulfilled") setUltimoCheckin(resCheckin.value);
      if (resMetas.status === "fulfilled") setMetas(resMetas.value);
      if (resPrazos.status === "fulfilled") setPrazos(resPrazos.value);
      if (resEscrita.status === "fulfilled") setAgendaEscrita(resEscrita.value);
    });

    return () => controle.abort();
  }, []);

  const aoAtualizarMeta = useCallback(
    async (disciplina: string, delta: number, metaExistente?: MetaEstudo, baseHoras?: number) => {
      const atualHoras = metaExistente?.horas_semanais_meta ?? baseHoras ?? 2;
      const novasHoras = Math.min(80, Math.max(0.5, Math.round((atualHoras + delta) * 2) / 2));

      if (metaExistente) {
        const atualizada = await atualizarMeta(metaExistente.id, {
          titulo: metaExistente.titulo,
          horas_semanais_meta: novasHoras,
          prazo_final: metaExistente.prazo_final,
          prioridade: metaExistente.prioridade,
          concluida: metaExistente.concluida,
        });
        setMetas((lista) => lista.map((m) => (m.id === atualizada.id ? atualizada : m)));
      } else {
        const prazoDisciplina = prazos.find(
          (p) => p.disciplina?.trim().toLocaleLowerCase("pt-BR") === disciplina.trim().toLocaleLowerCase("pt-BR"),
        )?.prazo;
        const criada = await criarMeta({
          titulo: disciplina,
          horas_semanais_meta: novasHoras,
          prazo_final: prazoDisciplina ?? null,
          prioridade: 3,
          concluida: false,
        });
        setMetas((lista) => [...lista, criada]);
      }
    },
    [prazos],
  );

  const aoSairRevisao = useCallback(() => {
    setModoRevisao(false);
    router.replace("/plano");
  }, [router]);

  return (
    <>
      <div className="semana-nav semana-sem-impressao">
        <div className="acoes">
          <button
            type="button"
            className="botao"
            disabled={ocupada}
            onClick={() => setInicio(deslocar(inicio, -7))}
          >
            Semana anterior
          </button>
          <button
            type="button"
            className="botao"
            disabled={ocupada || inicio === atual}
            onClick={() => setInicio(atual)}
          >
            Hoje
          </button>
          <button
            type="button"
            className="botao"
            disabled={ocupada}
            onClick={() => setInicio(deslocar(inicio, 7))}
          >
            Próxima semana
          </button>
        </div>
        <p role="status">
          {rotulo(inicio)} a {rotulo(deslocar(inicio, 6))}
        </p>
      </div>

      <Semana
        key={`${inicio}-${modoRevisao ? "rev" : "std"}`}
        inicio={inicio}
        atual={atual}
        modoRevisao={modoRevisao}
        materiais={materiais}
        compromissos={compromissos}
        perfil={perfil}
        ultimoCheckin={ultimoCheckin}
        metas={metas}
        prazos={prazos}
        agendaEscrita={agendaEscrita}
        ocupada={ocupada}
        setOcupada={setOcupada}
        aoAtualizarMeta={aoAtualizarMeta}
        resultadoConfirmacao={resultadoConfirmacao}
        setResultadoConfirmacao={setResultadoConfirmacao}
        aoSairRevisao={aoSairRevisao}
      />
    </>
  );
}
