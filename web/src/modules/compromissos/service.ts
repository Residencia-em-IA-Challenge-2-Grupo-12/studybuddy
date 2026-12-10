import { api } from "@/lib/api";

export type DadosCompromisso = { titulo: string; dias_semana: number[]; inicio: string; fim: string };
export type Compromisso = DadosCompromisso & { id: string };
export type Prazo = {
  id: string;
  origem: "material" | "meta";
  titulo: string;
  disciplina: string | null;
  prazo: string;
  dias_restantes: number;
  dificuldade: number | null;
  carga: "alta" | "baixa" | null;
  horas_estimadas: number | null;
};

const rota = "/fluxo/compromissos";
const item = (id: string) => `${rota}/${encodeURIComponent(id)}`;

export const listarCompromissos = (signal: AbortSignal) => api<Compromisso[]>(rota, { signal });
export const excluirCompromisso = (id: string) => api<void>(item(id), { method: "DELETE" });

export function salvarCompromisso(dados: DadosCompromisso, id?: string) {
  return api<Compromisso>(id ? item(id) : rota, {
    method: id ? "PUT" : "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(dados),
  });
}

export async function carregarPrazos(data: string, signal: AbortSignal) {
  const consulta = new URLSearchParams({ data_referencia: data });
  const [hoje, proximos] = await Promise.all([
    api<Prazo[]>(`/fluxo/prazos/hoje?${consulta}`, { signal }),
    api<Prazo[]>(`/fluxo/prazos/proximos?${consulta}&dias=7`, { signal }),
  ]);
  return { hoje, proximos: proximos.filter((prazo) => prazo.dias_restantes > 0) };
}
