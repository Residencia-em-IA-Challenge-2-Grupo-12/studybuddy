import type { PlanoResposta } from "@/modules/fluxo/types";

const CHAVE_REVISAO = "studybuddy.plano.revisao.v1";

export type PropostaPendente = {
  plano: PlanoResposta;
  mudancas?: string[];
  origem?: "assistente" | "recalculo" | "plano";
  criadoEm: string;
};

export function salvarPropostaPendente(proposta: Omit<PropostaPendente, "criadoEm">): void {
  if (typeof window === "undefined") return;
  try {
    const registro: PropostaPendente = {
      ...proposta,
      criadoEm: new Date().toISOString(),
    };
    window.sessionStorage.setItem(CHAVE_REVISAO, JSON.stringify(registro));
  } catch {
    // sessionStorage indisponível
  }
}

export function lerPropostaPendente(): PropostaPendente | null {
  if (typeof window === "undefined") return null;
  try {
    const bruto = window.sessionStorage.getItem(CHAVE_REVISAO);
    if (!bruto) return null;
    const dados = JSON.parse(bruto) as Partial<PropostaPendente>;
    if (!dados || typeof dados !== "object" || !dados.plano) return null;
    return dados as PropostaPendente;
  } catch {
    return null;
  }
}

export function limparPropostaPendente(): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(CHAVE_REVISAO);
  } catch {
    // ignora
  }
}
