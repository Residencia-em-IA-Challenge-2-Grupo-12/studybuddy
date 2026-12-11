import { ApiError, api } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { limparSessao, salvarSessao, type Sessao } from "@/lib/sessao";

import {
  conectarCalendarPitAgenda,
  desconectarAgendaEscrita,
  obterStatusAgendaEscrita,
  obterUrlOAuthAgendaEscrita,
} from "@/modules/fluxo/service";
import type {
  AgendaEscritaStatus,
  AgendaStatusResumo,
  AtualizarPerfilPayload,
  Conta,
  Exclusao,
  ExportacaoConta,
  PlanoConfirmadoResumo,
  PreferenciasNotificacao,
  Termo,
} from "./types";

const CHAVE_NOTIFICACOES = "studybuddy.notificacoes.v1";

const PREFS_PADRAO: PreferenciasNotificacao = {
  lembreteCheckin: true,
  inicioBloco: false,
  revisaoSemanal: true,
};

const json = (metodo: string, dados?: unknown): RequestInit => ({
  method: metodo,
  headers: { "Content-Type": "application/json" },
  body: dados === undefined ? undefined : JSON.stringify(dados),
});

export const obterTermo = () => api<Termo>("/conta/termo");

export async function cadastrar(dados: {
  email: string;
  senha: string;
  nome: string;
  consentimento: boolean;
  termo_versao: string;
}): Promise<Sessao> {
  const sessao = await api<Sessao>("/conta/cadastro", json("POST", dados));
  salvarSessao(sessao);
  return sessao;
}

export async function entrar(email: string, senha: string): Promise<Sessao> {
  const sessao = await api<Sessao>("/conta/login", json("POST", { email, senha }));
  salvarSessao(sessao);
  return sessao;
}

export async function iniciarLoginGoogle(gerenciar = false): Promise<void> {
  const { url_autorizacao } = await api<{ url_autorizacao: string | null }>(
    "/conta/google/iniciar", { credentials: "include" },
  );
  if (!url_autorizacao) throw new ApiError(503, "Entrar com Google está indisponível no modo mock.");
  if (gerenciar) window.sessionStorage.setItem("studybuddy.google.gerenciar", "1");
  else window.sessionStorage.removeItem("studybuddy.google.gerenciar");
  window.location.assign(url_autorizacao);
}

export async function trocarCodigoGoogle(codigo: string): Promise<Sessao> {
  if (MODO === "mock") throw new ApiError(503, "Entrar com Google está indisponível no modo mock.");
  const sessao = await api<Sessao>("/conta/google/trocar", json("POST", { codigo }));
  salvarSessao(sessao);
  return sessao;
}

export async function sair(): Promise<void> {
  await api<void>("/conta/sair", json("POST"));
  limparSessao();
}

export const minhaConta = (signal?: AbortSignal) => api<Conta>("/conta/eu", { signal });

export const atualizarPerfil = (dados: AtualizarPerfilPayload) =>
  api<Conta>("/conta/eu", json("PUT", dados));

export const revogarConsentimento = () =>
  api<Conta>("/conta/consentimento/revogar", json("POST"));

export const aceitarConsentimento = (termo_versao: string) =>
  api<Conta>("/conta/consentimento/aceitar", json("POST", { termo_versao }));

export const exportarDados = () => api<ExportacaoConta>("/conta/exportacao");

export const excluirConta = (senha?: string) => api<Exclusao>("/conta", json("DELETE", { senha }));

export async function obterPlanoConfirmadoResumo(signal?: AbortSignal): Promise<PlanoConfirmadoResumo | null> {
  try {
    return await api<PlanoConfirmadoResumo>("/fluxo/plano/confirmado", { signal });
  } catch (falha) {
    if (falha instanceof ApiError && falha.status === 404) return null;
    throw falha;
  }
}

export const obterStatusAgendaConta = (signal?: AbortSignal) =>
  api<AgendaStatusResumo>("/fluxo/agenda/status", { signal });

export const obterStatusAgendaEscritaConta = (signal?: AbortSignal) =>
  obterStatusAgendaEscrita(signal);

export const iniciarOAuthAgendaEscritaConta = (signal?: AbortSignal) =>
  obterUrlOAuthAgendaEscrita("conta", signal);

export const conectarCalendarPitConta = (): Promise<AgendaEscritaStatus> =>
  conectarCalendarPitAgenda();

export const desconectarAgendaEscritaConta = () => desconectarAgendaEscrita();

export function iniciaisDaConta(conta: Pick<Conta, "nome" | "email"> | null | undefined): string {
  if (!conta) return "ST";
  const partes = conta.nome.trim().split(/\s+/).filter(Boolean);
  if (partes.length >= 2) {
    return `${partes[0][0]}${partes[partes.length - 1][0]}`.toLocaleUpperCase("pt-BR");
  }
  const base = partes[0] || conta.email.trim() || "ST";
  return base.slice(0, 2).toLocaleUpperCase("pt-BR");
}

export function lerPreferenciasNotificacao(): PreferenciasNotificacao {
  if (typeof window === "undefined") return PREFS_PADRAO;
  try {
    const bruto = window.localStorage.getItem(CHAVE_NOTIFICACOES);
    if (!bruto) return PREFS_PADRAO;
    const salvo = JSON.parse(bruto) as Partial<PreferenciasNotificacao>;
    return {
      lembreteCheckin: typeof salvo.lembreteCheckin === "boolean" ? salvo.lembreteCheckin : PREFS_PADRAO.lembreteCheckin,
      inicioBloco: typeof salvo.inicioBloco === "boolean" ? salvo.inicioBloco : PREFS_PADRAO.inicioBloco,
      revisaoSemanal: typeof salvo.revisaoSemanal === "boolean" ? salvo.revisaoSemanal : PREFS_PADRAO.revisaoSemanal,
    };
  } catch {
    return PREFS_PADRAO;
  }
}

export function salvarPreferenciasNotificacao(prefs: PreferenciasNotificacao): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(CHAVE_NOTIFICACOES, JSON.stringify(prefs));
  } catch {
    // localStorage indisponível: mantém estado apenas em memória
  }
}
