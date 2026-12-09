"use client";

import { useCallback } from "react";

import { Dialogo } from "./Dialogo";
import { obterFonte } from "./service";
import { useLeitura } from "./useLeitura";

export function FonteModal({ id, fechar }: { id: string; fechar: () => void }) {
  const carregar = useCallback(() => obterFonte(id), [id]);
  const { dados: fonte, erro, recarregar } = useLeitura(carregar);
  return (
    <Dialogo titulo="Fonte" fechar={fechar}>
      {erro ? (
        <>
          <p className="falha" role="alert">{erro}</p>
          <button type="button" className="botao" onClick={recarregar}>Tentar novamente</button>
        </>
      ) : fonte ? (
        <article className="fonte-modal">
          <h3>{fonte.titulo}</h3>
          {fonte.pagina !== null && <p className="secundario">Página {fonte.pagina}</p>}
          <blockquote>{fonte.trecho}</blockquote>
          {(fonte.limites.length > 0 || fonte.evitar_uso_indevido || fonte.fronteira_nao_medica) && (
            <>
              <h3>Limites de uso</h3>
              <ul>
                {[...fonte.limites, fonte.evitar_uso_indevido, fonte.fronteira_nao_medica].filter(Boolean)
                  .map((limite, i) => <li key={i}>{limite}</li>)}
              </ul>
            </>
          )}
        </article>
      ) : <p role="status">Carregando fonte.</p>}
    </Dialogo>
  );
}
