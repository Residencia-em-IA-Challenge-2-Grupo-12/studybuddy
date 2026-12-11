import { limparFluxoArmazenado } from "./armazenamentoFluxo";
import { MODO } from "./modo";

/** Sessão do estudante ([8.2]): o token que a API devolve no cadastro ou no login.
 *  Fica no localStorage do navegador; a API guarda só o hash dele e ele expira (SESSAO_HORAS). */

const CHAVE = "studybuddy.sessao";
const CHAVE_EXPIRADA = "studybuddy.sessao.expirada";
const EVENTO_SESSAO = "studybuddy:sessao";

function notificarSessao(): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(EVENTO_SESSAO));
}

export type Sessao = { estudante_id: string; token: string; expira_em?: string | null };

export function registrarSessaoExpirada(): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.setItem(CHAVE_EXPIRADA, "1");
  } catch {
    // sessionStorage indisponível: o redirecionamento continua funcionando
  }
}

export function consumirAvisoSessaoExpirada(): boolean {
  if (typeof window === "undefined") return false;
  try {
    const expirou = window.sessionStorage.getItem(CHAVE_EXPIRADA) === "1";
    if (expirou) window.sessionStorage.removeItem(CHAVE_EXPIRADA);
    return expirou;
  } catch {
    return false;
  }
}

export function obterSessao(): Sessao | null {
  if (typeof window === "undefined") return null;
  try {
    const bruto = window.localStorage.getItem(CHAVE);
    if (!bruto) return null;
    const sessao = JSON.parse(bruto) as Sessao;
    const tokenValido = typeof sessao?.token === "string" && sessao.token.length > 0;
    const prazoValido = sessao?.expira_em == null ||
      (typeof sessao.expira_em === "string" && Date.parse(sessao.expira_em) > Date.now());
    if (!tokenValido || !prazoValido) {
      limparFluxoArmazenado(sessao?.estudante_id || null);
      window.localStorage.removeItem(CHAVE);
      if (tokenValido && !prazoValido) registrarSessaoExpirada();
      return null;
    }
    return sessao;
  } catch {
    return null;
  }
}

export function estudanteDoArmazenamento(): string | null {
  return MODO === "mock" ? "mock" : obterSessao()?.estudante_id || null;
}

export function temSessao(): boolean {
  return obterSessao() !== null;
}

export function assinarSessao(atualizar: () => void): () => void {
  let temporizador: number | undefined;

  function verificar() {
    window.clearTimeout(temporizador);
    const sessao = obterSessao();
    const restante = Date.parse(sessao?.expira_em ?? "") - Date.now();
    if (Number.isFinite(restante)) {
      temporizador = window.setTimeout(verificar, Math.min(Math.max(restante, 0), 2_147_483_647));
    }
    atualizar();
  }

  function aoMudarArmazenamento(evento: StorageEvent) {
    if (evento.key === CHAVE || evento.key === null) verificar();
  }

  verificar();
  window.addEventListener("storage", aoMudarArmazenamento);
  window.addEventListener(EVENTO_SESSAO, verificar);
  window.addEventListener("pageshow", verificar);
  document.addEventListener("visibilitychange", verificar);

  return () => {
    window.clearTimeout(temporizador);
    window.removeEventListener("storage", aoMudarArmazenamento);
    window.removeEventListener(EVENTO_SESSAO, verificar);
    window.removeEventListener("pageshow", verificar);
    document.removeEventListener("visibilitychange", verificar);
  };
}

export function salvarSessao(sessao: Sessao): void {
  try {
    window.sessionStorage.removeItem(CHAVE_EXPIRADA);
  } catch {
    // opcional
  }
  window.localStorage.setItem(CHAVE, JSON.stringify(sessao));
  notificarSessao();
}

export function limparSessao(opcoes?: { expirada?: boolean }): void {
  if (typeof window === "undefined") return;
  limparFluxoArmazenado(estudanteDoArmazenamento());
  try {
    window.localStorage.removeItem(CHAVE);
  } catch {
    // localStorage bloqueado
  }
  if (opcoes?.expirada) {
    registrarSessaoExpirada();
  } else {
    try {
      window.sessionStorage.removeItem(CHAVE_EXPIRADA);
    } catch {
      // opcional
    }
  }
  notificarSessao();
}
