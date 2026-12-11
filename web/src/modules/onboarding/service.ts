import { api } from "@/lib/api";
import {
  conectarCalendarPitAgenda,
  desconectarAgendaEscrita,
  obterStatusAgendaEscrita,
  obterUrlOAuthAgendaEscrita,
} from "@/modules/fluxo/service";
import type { AgendaEscritaStatus, Cronotipo, EntradaOnboarding } from "@/modules/fluxo/types";

export type { AgendaEscritaStatus };

export const ESCOPO_GOOGLE_CALENDAR_LEITURA = "https://www.googleapis.com/auth/calendar.readonly";

export type PerfilSalvo = {
  estudante_id?: string;
  nome: string;
  cronotipo: Cronotipo;
  sono: { inicio: string; fim: string };
  refeicoes: {
    cafe: string | null;
    almoco: string;
    jantar: string;
    duracao_min: number;
    incluir_cafe: boolean;
  };
  expediente_inicio: string;
  expediente_fim: string;
  agenda_conectada: boolean;
};

export type AtualizarPerfilOnboarding = {
  nome: string;
  cronotipo: Cronotipo;
  sono: { inicio: string; fim: string };
  refeicoes: EntradaOnboarding["refeicoes"];
  expediente_inicio: string;
  expediente_fim: string;
  agendaConectada: boolean;
};

export type Agenda = {
  conectada: boolean;
  modo: "somente_leitura";
  escopo?: string;
  calendar_id?: string;
  origem: "banco" | "env" | "nenhuma";
};

export type AutorizacaoAgenda = {
  url: string | null;
  escopo?: string;
  configurado: boolean;
};

export const consultarPerfil = (signal?: AbortSignal) => api<PerfilSalvo>("/fluxo/perfil", { signal });

export const atualizarPerfilOnboarding = (dados: AtualizarPerfilOnboarding) =>
  api<PerfilSalvo>("/fluxo/perfil", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(dados),
  });

export const consultarAgenda = (signal?: AbortSignal) => api<Agenda>("/fluxo/agenda/status", { signal });

export const obterAutorizacao = (signal?: AbortSignal, loginHint?: string) => {
  const params = new URLSearchParams();
  if (loginHint?.trim()) params.set("login_hint", loginHint.trim());
  const qs = params.toString();
  return api<AutorizacaoAgenda>(`/fluxo/agenda/oauth-url${qs ? `?${qs}` : ""}`, { signal });
};

export const desconectarAgenda = () => api<void>("/fluxo/agenda", { method: "DELETE" });

export const consultarAgendaEscrita = (signal?: AbortSignal) => obterStatusAgendaEscrita(signal);

export const obterAutorizacaoEscrita = (signal?: AbortSignal) =>
  obterUrlOAuthAgendaEscrita("onboarding", signal);

export const conectarCalendarPitOnboarding = () => conectarCalendarPitAgenda();

export const desconectarAgendaEscritaOnboarding = () => desconectarAgendaEscrita();
