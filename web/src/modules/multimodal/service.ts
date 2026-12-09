import { MODO } from "@/lib/modo";
import { extrairDocumento as extrairNaJornada } from "@/modules/jornada/extracoes";

import { FIXTURES_MOCK } from "./fixtures";
import type { Material, MaterialExtraido, ResultadoExtracao } from "./types";

export { FIXTURES_MOCK } from "./fixtures";
export type ModoApi = "mock" | "real";

export function modoApiAtual(): ModoApi {
  return MODO;
}

export function extrairPorFixtureMock(fixtureId: string): Promise<ResultadoExtracao> {
  const exemplo = FIXTURES_MOCK.find((item) => item.id === fixtureId);
  if (!exemplo) return Promise.reject(new Error("Exemplo de extração indisponível."));
  const arquivo = new File([], exemplo.resultado.documento.nome_arquivo);
  return extrairDocumento(arquivo, "");
}

export function extrairDocumento(arquivo: File, pedido?: string): Promise<ResultadoExtracao> {
  const form = new FormData();
  form.append("arquivo", arquivo);
  if (pedido?.trim()) form.append("pedido", pedido.trim());
  return extrairNaJornada(form);
}

/** Converte `MaterialExtraido` confirmado em `Material` sem perder nenhum campo ([6.1]). */
export function confirmarParaMaterial(item: MaterialExtraido): Material {
  return {
    id: item.id,
    disciplina: item.disciplina.trim(),
    titulo: item.titulo.trim(),
    carga: item.carga,
    horas_estimadas: Number(item.horas_estimadas),
    dificuldade: Number(item.dificuldade),
    prazo: item.prazo && item.prazo.trim() ? item.prazo.trim() : null,
  };
}
