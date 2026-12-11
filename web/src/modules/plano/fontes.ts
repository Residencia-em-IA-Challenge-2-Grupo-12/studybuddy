import type { PlanoResposta } from "@/modules/fluxo/types";

/** Fontes dos blocos que a mensagem do mentor cita, na ordem em que aparecem no texto. */
export function fontesCitadas(plano?: PlanoResposta): string[] {
  const texto = plano?.mensagem?.markdown.toLowerCase() ?? "";
  const fontes = new Set(plano?.proposta?.blocos.flatMap((bloco) => bloco.fontes ?? []));
  return [...fontes]
    .filter((fonte) => texto.includes(fonte.toLowerCase()))
    .sort((a, b) => texto.indexOf(a.toLowerCase()) - texto.indexOf(b.toLowerCase()));
}
