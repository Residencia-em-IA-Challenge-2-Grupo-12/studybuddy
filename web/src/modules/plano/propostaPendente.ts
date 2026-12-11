import { estudanteDoArmazenamento } from "@/lib/sessao";
import type { PlanoResposta } from "@/modules/fluxo/types";

function chaveRevisao(): string | null {
  const estudante = estudanteDoArmazenamento();
  return estudante ? `studybuddy.plano.revisao.v2:${estudante}` : null;
}

export type PropostaPendente = {
  plano: PlanoResposta;
  mudancas?: string[];
  origem?: "assistente" | "recalculo" | "plano";
  criadoEm: string;
};

export function salvarPropostaPendente(proposta: Omit<PropostaPendente, "criadoEm">): void {
  if (typeof window === "undefined") return;
  const chave = chaveRevisao();
  if (!chave) return;
  try {
    const registro: PropostaPendente = {
      ...proposta,
      criadoEm: new Date().toISOString(),
    };
    window.sessionStorage.setItem(chave, JSON.stringify(registro));
  } catch {
    // sessionStorage indisponível
  }
}

export function lerPropostaPendente(): PropostaPendente | null {
  if (typeof window === "undefined") return null;
  const chave = chaveRevisao();
  if (!chave) return null;
  try {
    const bruto = window.sessionStorage.getItem(chave);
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
  const chave = chaveRevisao();
  if (!chave) return;
  try {
    window.sessionStorage.removeItem(chave);
  } catch {
    // ignora
  }
}
