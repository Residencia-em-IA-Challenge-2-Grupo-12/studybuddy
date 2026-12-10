import type { Modo } from "@/lib/modo";
import type { PlanoResposta } from "@/modules/fluxo/types";

export type OrigemProcessamentoPlano = {
  tipo: "mock" | "llm" | "deterministico" | "fallback_deterministico";
  rotulo: string;
  detalhe: string;
};

/** Diferencia explicitamente no planejamento semanal:
 *  1. Modo mock (dados simulados locais em desenvolvimento/testes);
 *  2. Processamento enriquecido por modelo de linguagem (Analysis/Communication com LLM);
 *  3. Degradação controlada para fallback determinístico quando o LLM falha;
 *  4. Processamento determinístico previsto pela arquitetura (`MAESTRO_LLM=false`). */
export function descreverProcessamentoPlano(
  plano: PlanoResposta | undefined,
  modo: Modo,
): OrigemProcessamentoPlano | null {
  if (modo === "mock") {
    return {
      tipo: "mock",
      rotulo: "Modo mock de desenvolvimento",
      detalhe: "Plano simulado com fixtures locais, sem consulta à API ou aos seus dados persistidos.",
    };
  }

  if (!plano) return null;

  const rastro = plano.rastro ?? [];
  const analiseJustificou = rastro.find(
    (ev) => ev.agente === "Analysis" && ev.acao === "justificou as técnicas",
  );
  const comunicacao = rastro.find((ev) => ev.agente === "Communication");

  const falhaJustificativaLlm = Boolean(
    analiseJustificou &&
      (/falhou/i.test(analiseJustificou.detalhe) || /^0 de [1-9]\d* materiais/i.test(analiseJustificou.detalhe)),
  );
  const usouJustificativaLlm = Boolean(
    analiseJustificou && /^[1-9]\d* de \d+ materiais/i.test(analiseJustificou.detalhe),
  );

  // No Maestro: "escreveu a mensagem sem LLM (<Exc>)" indica fallback após erro do modelo;
  // "escreveu a mensagem (sem LLM)" indica modo determinístico configurado (`MAESTRO_LLM=false`).
  const falhaComunicacaoLlm = Boolean(
    comunicacao && /^escreveu a mensagem sem LLM \(/i.test(comunicacao.acao),
  );
  const usouComunicacaoLlm = Boolean(comunicacao && comunicacao.acao === "escreveu a mensagem");

  if (falhaComunicacaoLlm || falhaJustificativaLlm) {
    return {
      tipo: "fallback_deterministico",
      rotulo: "Processamento determinístico (degradação controlada)",
      detalhe:
        "Sua grade foi calculada e validada normalmente pelas regras do StudyBuddy sobre seus dados reais; o enriquecimento textual por modelo de linguagem não estava disponível.",
    };
  }

  if (usouComunicacaoLlm || usouJustificativaLlm) {
    return {
      tipo: "llm",
      rotulo: "Processamento com modelo de linguagem",
      detalhe:
        "Grade calculada e validada pelas regras circadianas do StudyBuddy, com justificativas e mensagem do mentor elaboradas por modelo de linguagem.",
    };
  }

  return {
    tipo: "deterministico",
    rotulo: "Processamento determinístico do sistema",
    detalhe:
      "Grade e mensagem geradas integralmente pelas regras circadianas e de validação do StudyBuddy sobre seus dados reais, sem acionar modelo de linguagem.",
  };
}
