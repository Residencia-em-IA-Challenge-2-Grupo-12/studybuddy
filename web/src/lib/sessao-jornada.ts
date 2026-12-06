import type { SessaoOut } from "./contrato-jornada";

const CHAVE_SESSAO = "studybuddy.sessao";
export const SESSAO_ENCERRADA = "studybuddy.sessao.encerrada";
let sessaoEmMemoria: SessaoOut | null = null;

export function sessaoAtual(): SessaoOut | null {
  if (sessaoEmMemoria || typeof window === "undefined") return sessaoEmMemoria;
  try {
    const bruto = sessionStorage.getItem(CHAVE_SESSAO);
    if (bruto) {
      const sessao = JSON.parse(bruto);
      if (sessao.tipo === "Bearer" && typeof sessao.token === "string" && typeof sessao.estudante_id === "string") {
        return sessao;
      }
    }
  } catch {
    // O estado em memória cobre navegadores com armazenamento bloqueado.
  }
  return null;
}

export function guardarSessao(sessao: SessaoOut | null) {
  sessaoEmMemoria = sessao;
  try {
    if (sessao) sessionStorage.setItem(CHAVE_SESSAO, JSON.stringify(sessao));
    else sessionStorage.removeItem(CHAVE_SESSAO);
  } catch {
    // A sessão continua disponível durante a navegação nesta aba.
  }
  if (!sessao) window.dispatchEvent(new Event(SESSAO_ENCERRADA));
}
