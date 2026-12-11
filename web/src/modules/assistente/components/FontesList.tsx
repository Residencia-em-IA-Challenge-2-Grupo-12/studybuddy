"use client";

import { useId } from "react";

import { linkDaReferencia } from "../referencias";
import type { OrigemFonte, Referencia } from "../types";

type Props = {
  fontes: string[];
  referencias?: Referencia[];
  origem_fonte?: OrigemFonte;
};

const TITULO_ORIGEM: Record<OrigemFonte, string> = {
  base_artigos: "Fontes consultadas (base de artigos)",
  material_estudante: "Fontes consultadas (material do estudante)",
  cadastro_estudante: "Cadastro",
  nenhuma: "Fontes consultadas",
};

/**
 * As fontes consultadas. Exibe título, autores, ano, revista, link/DOI e trecho expansível
 * quando disponível na resposta da API.
 */
export function FontesList({ fontes, referencias = [], origem_fonte }: Props) {
  const id = useId();
  const porFonte = new Map(referencias.map((r) => [r.fonte, r]));
  const titulo = origem_fonte ? TITULO_ORIGEM[origem_fonte] : "Fontes consultadas";

  return (
    <section className="fontes" aria-labelledby={id}>
      <h3 id={id}>{titulo}</h3>
      {fontes.length === 0 ? (
        <p className="texto-menor secundario">Nenhuma fonte consultada.</p>
      ) : (
        <ul className="fontes__lista">
          {fontes.map((nome) => {
            const ref = porFonte.get(nome);
            if (!ref?.titulo) {
              return (
                <li key={nome}>
                  <span>{nome}</span>
                  {ref?.trecho && (
                    <details className="fontes__trecho">
                      <summary>Ver trecho citado</summary>
                      <p>{ref.trecho}</p>
                    </details>
                  )}
                </li>
              );
            }
            const link = linkDaReferencia(ref);
            const detalhes = [ref.autores, ref.revista, ref.ano].filter(Boolean).join(" · ");
            return (
              <li key={nome}>
                <div>
                  {link ? (
                    <a href={link} target="_blank" rel="noopener noreferrer">
                      {ref.titulo}
                    </a>
                  ) : (
                    ref.titulo
                  )}
                  {detalhes ? <span className="fontes__detalhes"> — {detalhes}</span> : null}
                </div>
                <details className="fontes__trecho">
                  <summary>{ref.trecho ? "Ver trecho e detalhes" : "Ver detalhes da referência"}</summary>
                  {ref.trecho && <blockquote>{ref.trecho}</blockquote>}
                  <p className="texto-micro secundario">
                    Identificador: <code>{ref.fonte}</code>
                    {ref.doi ? ` · DOI: ${ref.doi}` : ""}
                    {ref.licenca ? ` · Licença: ${ref.licenca}` : ""}
                  </p>
                </details>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
