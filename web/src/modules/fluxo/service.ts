import { exigirPermitido } from "@/lib/veredito";
import { api } from "@/lib/api";

import type {
  CheckIn,
  ConfirmacaoPlanoResposta,
  ContextoEstudante,
  EntradaOnboarding,
  EscalasCheckIn,
  Material,
  PlanoResposta,
  PropostaGrade,
  RecalculoResposta,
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

export async function enviarCheckin(checkin: CheckIn, escalas?: EscalasCheckIn): Promise<CheckIn> {
  const carga = escalas
    ? {
        ...checkin,
        humor: escalas.humor,
        qualidade_sono: escalas.sono,
        fadiga: escalas.fadiga,
      }
    : checkin;
  return exigirPermitido(await api<CheckIn>("/fluxo/checkin", corpo(carga)));
}

export async function listarMateriais(): Promise<Material[]> {
  return exigirPermitido(await api<Material[]>("/fluxo/materiais"));
}

export async function enviarMateriais(materiais: Material[]): Promise<Material[]> {
  return exigirPermitido(await api<Material[]>("/fluxo/materiais", corpo({ materiais })));
}

export async function carregarPlano(): Promise<PlanoResposta> {
  return exigirPermitido(await api<PlanoResposta>("/fluxo/plano", corpo({})));
}

export async function recalcularPlano(
  motivo: "checkin" | "sessoes_nao_cumpridas" = "checkin",
  sessoes_nao_cumpridas: string[] = [],
): Promise<RecalculoResposta> {
  return exigirPermitido(
    await api<RecalculoResposta>("/fluxo/plano/recalcular", corpo({ motivo, sessoes_nao_cumpridas })),
  );
}

export async function confirmarPlano(proposta?: PropostaGrade): Promise<ConfirmacaoPlanoResposta> {
  const carga = proposta ? { proposta } : {};
  return exigirPermitido(await api<ConfirmacaoPlanoResposta>("/fluxo/confirmar", corpo(carga)));
}
