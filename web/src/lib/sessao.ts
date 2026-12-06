/** Sessão do estudante ([8.2]): o token que a API devolve no cadastro ou no login.
 *  Fica no localStorage do navegador; a API guarda só o hash dele e ele expira (SESSAO_HORAS). */

const CHAVE = "studybuddy.sessao";

export type Sessao = { estudante_id: string; token: string; expira_em: string };

export function obterSessao(): Sessao | null {
  if (typeof window === "undefined") return null;
  try {
    const bruto = window.localStorage.getItem(CHAVE);
    if (!bruto) return null;
    const sessao = JSON.parse(bruto) as Sessao;
    if (!sessao.token || new Date(sessao.expira_em).getTime() < Date.now()) {
      window.localStorage.removeItem(CHAVE);
      return null;
    }
    return sessao;
  } catch {
    return null;
  }
}

export function salvarSessao(sessao: Sessao): void {
  window.localStorage.setItem(CHAVE, JSON.stringify(sessao));
}

export function limparSessao(): void {
  if (typeof window !== "undefined") window.localStorage.removeItem(CHAVE);
}
