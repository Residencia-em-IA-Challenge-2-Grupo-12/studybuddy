/** Contrato de `POST /assistente/perguntar` e `GET /assistente/info`
 *  (api/app/modules/assistente/schemas.py), sem camada de tradução. */

export type Pipeline = "classico" | "agentes";
export type OrigemFonte = "base_artigos" | "material_estudante" | "cadastro_estudante" | "nenhuma";

/** Uma linha do rastro. `detalhe` pode conter quebras de linha (orquestrador.py:54-56). */
export type Evento = {
  agente: string;
  acao: string;
  detalhe: string;
  segundos: number;
};

/** Diagnóstico da Triagem. Vem cru: o modelo pode omitir chaves, e `restricoes` aceita qualquer
 *  chave que ele tenha devolvido (interpretar() filtra só o tipo do valor, não o nome). */
export type Diagnostico = {
  problema_principal?: string;
  objetivo?: string;
  restricoes?: Record<string, string>;
  tipo_resposta?: "plano" | "explicacao";
  consultas?: string[];
  falhou?: boolean;
};

/** O que o verificador encontrou. As listas contêm IDs `artigo_NN`, não nomes de arquivo. */
export type Verificacao = {
  recusa?: boolean;
  recusa_parcial?: boolean;
  citadas?: string[];
  fora_do_contexto?: string[];
  sem_citacao?: boolean;
  alterou?: boolean;
};

/** O veredito dos guardrails mora em `lib/veredito.ts`, porque o fluxo também consome. */
export type { Veredito } from "@/lib/veredito";

import type { Veredito } from "@/lib/veredito";

/** Resultado da barreira de guardrails (ver `lib/veredito.ts`). */

/** Como mostrar uma fonte. Os chunks da camada ouro trazem tudo; os 20 resumos antigos só `fonte`. */
export type Referencia = {
  /** Identificador citado no texto (`[Fonte: <fonte>]`). */
  fonte: string;
  titulo: string | null;
  autores: string | null;
  ano: number | null;
  revista: string | null;
  doi: string | null;
  url: string | null;
  licenca: string | null;
  trecho?: string | null;
};

export type Resposta = {
  pipeline: Pipeline;
  pergunta: string;
  resposta: string;
  /** Identificadores das fontes consultadas (`artigo_<hash>` na ouro ou PDF enviado pelo estudante), sem repetir. */
  fontes: string[];
  /** Uma por fonte, na ordem de `fontes`. Opcional: um servidor anterior não manda o campo. */
  referencias?: Referencia[];
  /** Indica se a resposta veio da base científica de artigos ou do material enviado pelo estudante. */
  origem_fonte?: OrigemFonte;
  /** Distância L2 do primeiro trecho. Não finito chega como `null` no JSON. */
  d1: number | null;
  barrada_pelo_porteiro: boolean;
  /** Porteiro rebaixado ([4.7]): a pergunta ficou longe da base de artigos; a resposta vem sem fonte. */
  sem_evidencia?: boolean;
  chamadas_llm: number;
  diagnostico: Diagnostico | null;
  verificacao: Verificacao | null;
  /** Opcional de propósito: um servidor anterior à barreira não manda o campo. */
  veredito?: Veredito | null;
  latencia_s: number;
  rastro: Evento[];
  /** Sessão em que a resposta foi guardada e o que o Maestro entendeu da pergunta. */
  sessao_id?: string | null;
  diretiva?: { intencao: string; rota: string } | null;
};

/** Conversa guardada no servidor (`GET /maestro/sessoes/atual`). */
export type SessaoConversa = {
  sessao_id: string;
  mensagens: { papel: "estudante" | "maestro"; texto: string; dados: unknown }[];
};

export type Info = {
  pipeline: Pipeline;
  llm: string;
  triagem: string | null;
  embedding: string;
  top_k: number;
  porteiro_tau: number | null;
};
