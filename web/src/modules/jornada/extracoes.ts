import { api } from "@/lib/api";
import type { ConfirmarExtracaoIn, ExtracaoConfirmadaOut, ExtracaoOut } from "@/lib/contrato-jornada";
import type { JanelaExtraida, Material, ResultadoExtracao } from "@/modules/multimodal/types";

import { corpoJson } from "./service";

export async function extrairDocumento(form: FormData): Promise<ResultadoExtracao> {
  const extracao = await api<ExtracaoOut>("/api/v1/materiais/extracoes", { method: "POST", body: form });
  return {
    ...extracao,
    documento: { ...extracao.documento, paginas: extracao.documento.paginas ?? null },
    materiais: extracao.materiais.map((m) => ({
      ...m,
      prazo: m.prazo ?? null,
      requer_confirmacao: m.requer_confirmacao ?? true,
      evidencias: Object.fromEntries(Object.entries(m.evidencias).map(([campo, evidencia]) => [
        campo, { ...evidencia, pagina: evidencia.pagina ?? null, regiao: evidencia.regiao ?? null },
      ])),
    })),
    janelas: extracao.janelas.map(normalizarJanela),
  };
}

function normalizarJanela(item: ExtracaoOut["janelas"][number]): JanelaExtraida {
  const { evidencia } = item;
  return {
    ...item,
    descricao: item.descricao ?? "",
    evidencia: { ...evidencia, pagina: evidencia.pagina ?? null, regiao: evidencia.regiao ?? null },
  };
}

export async function confirmarExtracao(
  resultado: ResultadoExtracao,
  materiais: Material[],
  janelas: { indice: number; dados: JanelaExtraida }[],
): Promise<{ materiais: Material[]; janelas: JanelaExtraida[] }> {
  const entrada: ConfirmarExtracaoIn = {
    extracao_id: resultado.extracao_id ?? resultado.documento.id,
    aprovado: true,
    materiais,
    janelas: janelas.map(({ indice, dados: { janela, tipo, descricao } }) => ({ indice, janela, tipo, descricao })),
  };
  const confirmado = await api<ExtracaoConfirmadaOut>("/api/v1/materiais/confirmar", corpoJson(entrada));
  return { materiais: confirmado.materiais, janelas: confirmado.janelas.map(normalizarJanela) };
}

export function removerMaterialDoAcervo(id: string) {
  return api<void>(`/api/v1/materiais/${id}`, { method: "DELETE" });
}
