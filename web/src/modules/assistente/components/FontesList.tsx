"use client";

import { useId } from "react";

import { linkDaReferencia } from "../referencias";
import type { Referencia } from "../types";

type Props = {
  fontes: string[];
  referencias?: Referencia[];
};

/**
 * As fontes consultadas. Com a base da camada ouro, cada uma mostra título, autores, ano, revista e o link
 * do DOI; no índice antigo, só o nome do arquivo. Nomes longos quebram linha em vez de estourar a coluna.
 */
export function FontesList({ fontes, referencias = [] }: Props) {
  const id = useId();
  const porFonte = new Map(referencias.map((r) => [r.fonte, r]));

  return (
    <section className="fontes" aria-labelledby={id}>
      <h3 id={id}>Fontes consultadas</h3>
      {fontes.length === 0 ? (
        <p className="texto-menor secundario">Nenhuma fonte consultada.</p>
      ) : (
        <ul className="fontes__lista">
          {fontes.map((nome) => {
            const ref = porFonte.get(nome);
            if (!ref?.titulo) return <li key={nome}>{nome}</li>;
            const link = linkDaReferencia(ref);
            const detalhes = [ref.autores, ref.revista, ref.ano].filter(Boolean).join(" · ");
            return (
              <li key={nome}>
                {link ? (
                  <a href={link} target="_blank" rel="noopener noreferrer">
                    {ref.titulo}
                  </a>
                ) : (
                  ref.titulo
                )}
                {detalhes ? <span className="fontes__detalhes"> — {detalhes}</span> : null}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
