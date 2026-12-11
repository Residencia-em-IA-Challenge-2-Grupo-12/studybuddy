import type { OrigemFonte, Pipeline } from "../types";

type Props = {
  pipeline: Pipeline;
  latencia_s: number;
  origem_fonte?: OrigemFonte;
};

const NOMES: Record<Pipeline, string> = {
  classico: "clássico",
  agentes: "multiagente",
};

const ORIGENS: Record<OrigemFonte, string> = {
  base_artigos: "base de artigos",
  material_estudante: "material do estudante",
  cadastro_estudante: "seus materiais cadastrados",
  nenhuma: "sem consulta à base",
};

/** Metadado como texto tipográfico: hierarquia por peso e cor, sem cápsula, sem borda, sem ícone. */
export function MetadadoResposta({ pipeline, latencia_s, origem_fonte }: Props) {
  const segundos = latencia_s.toFixed(1).replace(".", ",");

  return (
    <p className="resultado__meta texto-menor secundario">
      pipeline <span className="resultado__pipeline">{NOMES[pipeline]}</span>
      {origem_fonte ? (
        <>
          {" · "}fonte <span className="resultado__pipeline">{ORIGENS[origem_fonte]}</span>
        </>
      ) : null}
      {" · "}
      {segundos} s
    </p>
  );
}
