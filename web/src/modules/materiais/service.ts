import { api } from "@/lib/api";
import type { Material } from "@/modules/fluxo/types";

type Campos = Omit<Material, "id">;

export const listarMateriais = (signal?: AbortSignal) => api<Material[]>("/fluxo/materiais", { signal });

export function salvarMaterial(dados: Campos, id?: string) {
  return api<Material>(id === undefined ? "/fluxo/materiais/itens" : `/fluxo/materiais/${encodeURIComponent(id)}`, {
    method: id === undefined ? "POST" : "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(dados),
  });
}

export const excluirMaterial = (id: string) => api<void>(`/fluxo/materiais/${encodeURIComponent(id)}`, { method: "DELETE" });
