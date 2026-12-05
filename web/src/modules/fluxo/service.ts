import { exigirPermitido } from "@/lib/veredito";
import { api } from "@/lib/api";

import type {
  CheckIn,
  ContextoEstudante,
  EntradaOnboarding,
  EscalasCheckIn,
  Material,
  PlanoResposta,
} from "./types";

/** Rotas de onboarding, check-in e materiais estão ligadas ao backend (`/fluxo/contexto`,
 *  `/fluxo/checkin`, `/fluxo/materiais`); `/fluxo/plano` e `/fluxo/confirmar` seguem no mock
 *  até a etapa seguinte do fluxo ponta a ponta.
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

export async function enviarMateriais(materiais: Material[]): Promise<Material[]> {
  return exigirPermitido(await api<Material[]>("/fluxo/materiais", corpo({ materiais })));
}

export async function carregarPlano(): Promise<PlanoResposta> {
  return exigirPermitido(await api<PlanoResposta>("/fluxo/plano", corpo({})));
}

export async function confirmarPlano(): Promise<{ sincronizado: boolean }> {
  return exigirPermitido(await api<{ sincronizado: boolean }>("/fluxo/confirmar", corpo({})));
}
