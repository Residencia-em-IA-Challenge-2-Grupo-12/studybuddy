import { exigirPermitido } from "@/lib/veredito";
import { api } from "@/lib/api";

import type {
  CheckIn,
  CheckInRegistrado,
  ConfirmacaoPlanoResposta,
  ContextoEstudante,
  EntradaOnboarding,
  EscalasCheckIn,
  Material,
  PlanoResposta,
  PropostaGrade,
  RecalculoResposta,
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
  return api<{ semana_inicio: string; proposta: PropostaGrade; confirmado_em: string }>(
    `/fluxo/plano/confirmado?${parametros}`, { signal },
  );
}

export async function enviarMateriais(materiais: Material[]): Promise<Material[]> {
  return exigirPermitido(await api<Material[]>("/fluxo/materiais", corpo({ materiais })));
}

export async function carregarPlano(semana_inicio?: string, signal?: AbortSignal): Promise<PlanoResposta> {
  return exigirPermitido(await api<PlanoResposta>("/fluxo/plano", { ...corpo({ semana_inicio }), signal }));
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

export async function confirmarPlano(proposta?: PropostaGrade): Promise<ConfirmacaoPlanoResposta> {
  const carga = proposta ? { proposta } : {};
  return exigirPermitido(await api<ConfirmacaoPlanoResposta>("/fluxo/confirmar", corpo(carga)));
}
