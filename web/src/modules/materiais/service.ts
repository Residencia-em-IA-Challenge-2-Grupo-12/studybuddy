import { ApiError, api } from "@/lib/api";
import type { Material } from "@/modules/fluxo/types";

type Campos = Omit<Material, "id">;

export type DocumentoMetadados = {
  documento_id: string;
  nome_arquivo: string;
  tipo: string;
  sha256: string;
  criado_em: string | null;
  trechos_indexados: number;
  materiais_vinculados: string[];
};

export const listarMateriais = (signal?: AbortSignal) => api<Material[]>("/fluxo/materiais", { signal });

export function salvarMaterial(dados: Campos, id?: string) {
  return api<Material>(id === undefined ? "/fluxo/materiais/itens" : `/fluxo/materiais/${encodeURIComponent(id)}`, {
    method: id === undefined ? "POST" : "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(dados),
  });
}

export const excluirMaterial = (id: string) =>
  api<void>(`/fluxo/materiais/${encodeURIComponent(id)}`, { method: "DELETE" });

export async function listarDocumentosMetadados(signal?: AbortSignal): Promise<DocumentoMetadados[]> {
  try {
    return await api<DocumentoMetadados[]>("/multimodal/documentos/metadados", { signal });
  } catch (falha) {
    if (falha instanceof ApiError && falha.status === 404) {
      const ids = await api<string[]>("/multimodal/documentos", { signal });
      return ids.map((documento_id) => ({
        documento_id,
        nome_arquivo: documento_id,
        tipo: "documento",
        sha256: "",
        criado_em: null,
        trechos_indexados: 0,
        materiais_vinculados: [],
      }));
    }
    throw falha;
  }
}

export const excluirDocumento = (documentoId: string) =>
  api<void>(`/multimodal/documentos/${encodeURIComponent(documentoId)}`, { method: "DELETE" });
