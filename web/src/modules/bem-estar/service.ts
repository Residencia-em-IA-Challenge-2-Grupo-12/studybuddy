import { api } from "@/lib/api";

export type DiaSemanaCurto = "seg" | "ter" | "qua" | "qui" | "sex" | "sab" | "dom";

export type DiaBemEstar = {
  dia: string;
  dia_semana: DiaSemanaCurto;
  horas_sono: number | null;
  energia: number | null;
  estresse: number | null;
  humor: number | null;
  qualidade_sono: number | null;
  fadiga: number | null;
  indice_capacidade: number | null;
  sessoes_concluidas: number;
  minutos_estudados: number;
};

export type LeituraBemEstar = {
  resumo: string;
  funcionou: string[];
  pesou: string[];
  ajustar: string[];
};

export type ResumoBemEstar = {
  semana_inicio: string;
  semana_fim: string;
  sono_medio_h: number | null;
  delta_sono_medio_h: number | null;
  noites_abaixo_meta: number;
  delta_noites_abaixo_meta: number | null;
  meta_sono_h: number;
  energia_media: number | null;
  delta_energia_media: number | null;
  estresse_medio: number | null;
  delta_estresse_medio: number | null;
  sessoes_concluidas: number;
  delta_sessoes_concluidas: number | null;
  sessoes_planejadas: number;
  total_checkins: number;
  dias: DiaBemEstar[];
  leitura: LeituraBemEstar;
};

export function obterResumoBemEstar(semanaInicio?: string, signal?: AbortSignal): Promise<ResumoBemEstar> {
  const caminho = semanaInicio
    ? `/fluxo/bem-estar/resumo?${new URLSearchParams({ semana_inicio: semanaInicio })}`
    : "/fluxo/bem-estar/resumo";
  return api<ResumoBemEstar>(caminho, { signal });
}
