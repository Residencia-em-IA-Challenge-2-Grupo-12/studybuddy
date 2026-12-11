import { api } from "@/lib/api";

export type MetaEstudo = {
  id: string;
  estudante_id?: string;
  titulo: string;
  horas_semanais_meta: number;
  prazo_final: string | null;
  prioridade: number;
  concluida: boolean;
};

export type MetaPayload = {
  id?: string;
  titulo: string;
  horas_semanais_meta: number;
  prazo_final?: string | null;
  prioridade?: number;
  concluida?: boolean;
};

const json = (metodo: string, dados: unknown): RequestInit => ({
  method: metodo,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(dados),
});

export const listarMetas = (signal?: AbortSignal) => api<MetaEstudo[]>("/fluxo/metas", { signal });

export const criarMeta = (dados: MetaPayload) => api<MetaEstudo>("/fluxo/metas", json("POST", dados));

export const atualizarMeta = (metaId: string, dados: Omit<MetaPayload, "id">) =>
  api<MetaEstudo>(`/fluxo/metas/${encodeURIComponent(metaId)}`, json("PUT", dados));

export const excluirMeta = (metaId: string) =>
  api<void>(`/fluxo/metas/${encodeURIComponent(metaId)}`, { method: "DELETE" });
