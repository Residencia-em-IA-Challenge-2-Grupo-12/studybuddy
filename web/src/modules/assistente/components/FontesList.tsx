"use client";

import { useId } from "react";

import type { OrigemFonte } from "../types";

type Props = {
  fontes: string[];
  origem_fonte?: OrigemFonte;
};

const TITULO_ORIGEM: Record<OrigemFonte, string> = {
  base_artigos: "Fontes consultadas (base de artigos)",
  material_estudante: "Fontes consultadas (material do estudante)",
  nenhuma: "Fontes consultadas",
};

/** Os arquivos consultados, pelo nome. Nomes longos quebram linha em vez de estourar a coluna. */
export function FontesList({ fontes, origem_fonte }: Props) {
  const id = useId();
  const titulo = origem_fonte ? TITULO_ORIGEM[origem_fonte] : "Fontes consultadas";

  return (
    <section className="fontes" aria-labelledby={id}>
      <h3 id={id}>{titulo}</h3>
      {fontes.length === 0 ? (
        <p className="texto-menor secundario">Nenhuma fonte consultada.</p>
      ) : (
        <ul className="fontes__lista">
          {fontes.map((nome) => (
            <li key={nome}>{nome}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
