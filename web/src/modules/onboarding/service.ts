import { api } from "@/lib/api";
import type { EntradaOnboarding } from "@/modules/fluxo/types";

export type PerfilSalvo = Required<Omit<EntradaOnboarding, "agendaConectada" | "refeicoes">> & {
  refeicoes: Required<EntradaOnboarding["refeicoes"]>;
  agenda_conectada: boolean;
};

export type Agenda = {
  conectada: boolean;
  modo: "somente_leitura";
  origem: "banco" | "env" | "nenhuma";
};

export const consultarPerfil = (signal: AbortSignal) => api<PerfilSalvo>("/fluxo/perfil", { signal });
export const consultarAgenda = (signal?: AbortSignal) => api<Agenda>("/fluxo/agenda/status", { signal });
export const obterAutorizacao = (signal?: AbortSignal) =>
  api<{ url: string | null; configurado: boolean }>("/fluxo/agenda/oauth-url", { signal });
export const desconectarAgenda = () => api<void>("/fluxo/agenda", { method: "DELETE" });
