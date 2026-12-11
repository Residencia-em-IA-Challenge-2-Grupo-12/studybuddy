import { api } from "@/lib/api";

import type { Info, Pipeline, Resposta } from "./types";

/** Qual pipeline e quais modelos este servidor usa. */
export function obterInfo(signal?: AbortSignal): Promise<Info> {
  return api<Info>("/assistente/info", { signal });
}

const registro = (valor: unknown): valor is Record<string, unknown> =>
  typeof valor === "object" && valor !== null && !Array.isArray(valor);
const texto = (valor: unknown) => typeof valor === "string";
const numero = (valor: unknown) => typeof valor === "number" && Number.isFinite(valor);
const listaTexto = (valor: unknown) => Array.isArray(valor) && valor.every(texto);

function respostaValida(valor: unknown): valor is Resposta {
  if (!registro(valor)) return false;
  const { resposta, pipeline, fontes, referencias, diagnostico, verificacao, veredito, rastro } = valor;
  return (pipeline === "classico" || pipeline === "agentes")
    && texto(resposta) && !!(resposta as string).trim() && listaTexto(fontes)
    && texto(valor.pergunta) && typeof valor.barrada_pelo_porteiro === "boolean"
    && numero(valor.latencia_s) && numero(valor.chamadas_llm) && (valor.d1 === null || numero(valor.d1))
    && (valor.origem_fonte === undefined || ["nenhuma", "base_artigos", "material_estudante"].some((origem) => origem === valor.origem_fonte))
    && (referencias === undefined || (Array.isArray(referencias) && referencias.every((ref) =>
      registro(ref) && texto(ref.fonte) && (ref.ano == null || numero(ref.ano))
      && ["titulo", "autores", "revista", "doi", "url", "licenca", "trecho"].every((chave) => ref[chave] == null || texto(ref[chave])))))
    && (diagnostico == null || (registro(diagnostico)
      && ["problema_principal", "objetivo"].every((chave) => diagnostico[chave] == null || texto(diagnostico[chave]))
      && (diagnostico.consultas == null || listaTexto(diagnostico.consultas))
      && (diagnostico.restricoes == null || (registro(diagnostico.restricoes) && Object.values(diagnostico.restricoes).every(texto)))))
    && (verificacao == null || (registro(verificacao)
      && ["citadas", "fora_do_contexto"].every((chave) => verificacao[chave] == null || listaTexto(verificacao[chave]))))
    && (veredito == null || (registro(veredito) && (veredito.categoria == null || texto(veredito.categoria))
      && (veredito.motivos == null || listaTexto(veredito.motivos))))
    && Array.isArray(rastro) && rastro.every((evento) =>
      registro(evento) && texto(evento.agente) && texto(evento.acao) && numero(evento.segundos));
}

/** Uma pergunta ao assistente. O `pipeline` vai sempre explícito no corpo, então a mesma tela
 *  funciona contra um servidor só e contra os dois containers do docker-compose. */
export async function perguntar(pergunta: string, pipeline: Pipeline, signal?: AbortSignal): Promise<Resposta> {
  const resposta = await api<unknown>("/assistente/perguntar", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pergunta, pipeline }),
    signal,
  });
  if (!respostaValida(resposta)) throw new Error("Resposta inválida do assistente.");
  return resposta;
}
