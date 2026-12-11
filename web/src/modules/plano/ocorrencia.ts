import type { BlocoEstudo, RegistroHistoricoEstudo } from "@/modules/fluxo/types";

/** Id da sessão no histórico. O `id` do bloco ("b01") se repete a cada plano; a ocorrência é única por dia e horário. */
export function ocorrenciaDoBloco(bloco: BlocoEstudo): string | undefined {
  return bloco.bloco_ocorrencia_id ?? undefined;
}

export function blocoConcluido(bloco: BlocoEstudo, historico: RegistroHistoricoEstudo[]): boolean {
  const ocorrencia = ocorrenciaDoBloco(bloco);
  return historico.some(
    (item) =>
      item.concluido &&
      (item.bloco_ocorrencia_id && ocorrencia
        ? item.bloco_ocorrencia_id === ocorrencia
        : item.material_id === bloco.material_id && item.dia === bloco.dia),
  );
}
