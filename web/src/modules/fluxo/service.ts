import { ApiError, api } from "@/lib/api";
import { exigirPermitido } from "@/lib/veredito";

import type {
  AgendaEscritaStatus,
  AutorizacaoAgendaEscrita,
  CheckIn,
  CheckInRegistrado,
  ConfirmacaoPlanoPayload,
  ConfirmacaoPlanoResposta,
  ContextoEstudante,
  EntradaOnboarding,
  EscalasCheckIn,
  Material,
  PlanoConfirmadoSalvo,
  PlanoResposta,
  PrazoItem,
  PropostaGrade,
  RecalculoResposta,
  RegistroHistoricoEstudo,
  SessaoConcluirPayload,
  UltimoCheckIn,
} from "./types";

/** Todas as rotas da jornada estão ligadas ao backend: onboarding, check-in, materiais, plano pelo
 *  Maestro (`/fluxo/plano`), recálculo (`/fluxo/plano/recalcular`) e confirmação (`/fluxo/confirmar`).
 *
 *  Todo retorno passa por `exigirPermitido`: se o guardrail barrou, o serviço lança `BloqueioError`
 *  e o dado não circula. */

const corpo = (dados: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(dados),
});

export async function carregarContexto(entrada: EntradaOnboarding): Promise<ContextoEstudante> {
  return exigirPermitido(await api<ContextoEstudante>("/fluxo/contexto", corpo(entrada)));
}

export async function enviarCheckin(checkin: CheckIn, escalas?: Partial<EscalasCheckIn>): Promise<CheckInRegistrado> {
  const carga = escalas
    ? {
        ...checkin,
        humor: escalas.humor,
        qualidade_sono: escalas.sono,
        fadiga: escalas.fadiga,
      }
    : checkin;
  return exigirPermitido(await api<CheckInRegistrado>("/fluxo/checkin", corpo(carga)));
}

export function obterUltimoCheckin(signal?: AbortSignal): Promise<UltimoCheckIn> {
  return api<UltimoCheckIn>("/fluxo/checkin/ultimo", { signal });
}

export function obterPlanoConfirmado(semanaInicio: string, signal?: AbortSignal) {
  const parametros = new URLSearchParams({ semana_inicio: semanaInicio });
  return api<PlanoConfirmadoSalvo>(
    `/fluxo/plano/confirmado?${parametros}`, { signal },
  );
}

export async function obterPlanoConfirmadoAtual(
  semanaInicio?: string,
  signal?: AbortSignal,
): Promise<PlanoConfirmadoSalvo | null> {
  const caminho = semanaInicio
    ? `/fluxo/plano/confirmado?${new URLSearchParams({ semana_inicio: semanaInicio })}`
    : "/fluxo/plano/confirmado";
  try {
    return await api<PlanoConfirmadoSalvo>(caminho, { signal });
  } catch (falha) {
    if (falha instanceof ApiError && falha.status === 404) return null;
    throw falha;
  }
}

/** O plano desta semana ou, sem ele, o de uma semana que ainda vai começar. `/plano/confirmado` sem semana devolve o
 *  último confirmado: confirmar a próxima semana na sexta escondia as sessões de hoje, e um plano antigo voltava. */
export async function obterPlanoVigente(semanaAtual: string, signal?: AbortSignal): Promise<PlanoConfirmadoSalvo | null> {
  const daSemana = await obterPlanoConfirmadoAtual(semanaAtual, signal);
  if (daSemana) return daSemana;
  const ultimo = await obterPlanoConfirmadoAtual(undefined, signal);
  return ultimo && ultimo.semana_inicio > semanaAtual ? ultimo : null;
}

export function listarHistoricoSessoes(
  semanaInicio?: string,
  signal?: AbortSignal,
): Promise<RegistroHistoricoEstudo[]> {
  const caminho = semanaInicio
    ? `/fluxo/historico?${new URLSearchParams({ semana_inicio: semanaInicio })}`
    : "/fluxo/historico";
  return api<RegistroHistoricoEstudo[]>(caminho, { signal });
}

export function concluirSessao(dados: SessaoConcluirPayload): Promise<RegistroHistoricoEstudo> {
  return api<RegistroHistoricoEstudo>("/fluxo/sessoes/concluir", corpo(dados));
}

export function listarPrazosProximos(dias = 31, signal?: AbortSignal): Promise<PrazoItem[]> {
  const parametros = new URLSearchParams({ dias: String(dias) });
  return api<PrazoItem[]>(`/fluxo/prazos/proximos?${parametros}`, { signal });
}

export async function enviarMateriais(materiais: Material[]): Promise<Material[]> {
  return exigirPermitido(await api<Material[]>("/fluxo/materiais", corpo({ materiais })));
}

export async function carregarPlano(
  semana_inicio?: string,
  signal?: AbortSignal,
  pedido?: string,
): Promise<PlanoResposta> {
  const carga: { semana_inicio?: string; pedido?: string } = {};
  if (semana_inicio) carga.semana_inicio = semana_inicio;
  if (pedido && pedido.trim()) carga.pedido = pedido.trim();
  return exigirPermitido(await api<PlanoResposta>("/fluxo/plano", { ...corpo(carga), signal }));
}

export function podeConfirmarPlano(plano: PlanoResposta) {
  return !!plano.proposta && plano.validacao?.status === "APROVADO" && plano.aprovado !== false;
}

export async function recalcularPlano(
  motivo: "checkin" | "sessoes_nao_cumpridas" = "checkin",
  sessoes_nao_cumpridas: string[] = [],
  semana_inicio?: string,
  signal?: AbortSignal,
): Promise<RecalculoResposta> {
  const resultado = await api<RecalculoResposta>(
    "/fluxo/plano/recalcular",
    { ...corpo({ motivo, sessoes_nao_cumpridas, semana_inicio }), signal },
  );
  exigirPermitido(resultado.plano);
  return resultado;
}

function ehPropostaGrade(
  valor: PropostaGrade | ConfirmacaoPlanoPayload,
): valor is PropostaGrade {
  return "blocos" in valor && Array.isArray(valor.blocos);
}

export async function confirmarPlano(
  entrada?: PropostaGrade | ConfirmacaoPlanoPayload,
): Promise<ConfirmacaoPlanoResposta> {
  const carga = entrada ? (ehPropostaGrade(entrada) ? { proposta: entrada } : entrada) : {};
  return exigirPermitido(await api<ConfirmacaoPlanoResposta>("/fluxo/confirmar", corpo(carga)));
}

export const obterStatusAgendaEscrita = (signal?: AbortSignal) =>
  api<AgendaEscritaStatus>("/fluxo/agenda/escrita/status", { signal });

export const obterUrlOAuthAgendaEscrita = (
  origem: "conta" | "onboarding",
  signal?: AbortSignal,
) => {
  const params = new URLSearchParams({ origem });
  return api<AutorizacaoAgendaEscrita>(`/fluxo/agenda/escrita/oauth-url?${params}`, {
    credentials: "include",
    signal,
  });
};

export const conectarCalendarPitAgenda = (dados: { estudante_sintetico?: string } = {}) =>
  api<AgendaEscritaStatus>("/fluxo/agenda/calendarpit/conectar", corpo(dados));

export const desconectarAgendaEscrita = () =>
  api<void>("/fluxo/agenda/escrita", { method: "DELETE" });
