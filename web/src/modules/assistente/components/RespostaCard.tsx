"use client";

import Link from "next/link";
import { useEffect, useId, useRef } from "react";

import { bloqueou } from "@/lib/veredito";
import { Markdown } from "@/modules/plano/Markdown";

import { citacoesDaResposta, numerarCitacoes, rotulo } from "../referencias";
import type { Resposta } from "../types";
import { DetalhesTecnicos } from "./DetalhesTecnicos";
import { EstadoRecusa } from "./EstadoRecusa";
import { FontesList } from "./FontesList";
import { MetadadoResposta } from "./MetadadoResposta";


const ROTAS_DO_PLANO = new Set(["planejar", "reajustar", "reducao_danos"]);

type Props = {
  resposta: Resposta;
  focar: boolean;
};

export function RespostaCard({ resposta, focar }: Props) {
  const idTitulo = useId();
  const titulo = useRef<HTMLHeadingElement>(null);

  // Cada resposta nova leva o foco ao título: quem usa leitor de tela ou teclado sabe onde o resultado começa.
  useEffect(() => {
    if (focar) titulo.current?.focus();
  }, [resposta, focar]);

  const peloPorteiro = resposta.barrada_pelo_porteiro;
  const peloModelo = resposta.verificacao?.recusa === true;
  const peloGuardrail = bloqueou(resposta.veredito);
  const recusada = peloPorteiro || peloModelo || peloGuardrail;
  const verificacao = resposta.verificacao;
  const semEvidencia = resposta.sem_evidencia || resposta.origem_fonte === "nenhuma"
    || (resposta.origem_fonte === "material_estudante" && !resposta.fontes.length);
  const fontes = semEvidencia || recusada ? [] : resposta.fontes;
  const citadas = citacoesDaResposta(verificacao?.citadas ?? [], fontes);
  const origem = fontes.length || resposta.origem_fonte === "cadastro_estudante" ? resposta.origem_fonte : undefined;

  return (
    <article className="resultado" aria-labelledby={idTitulo}>
      <h2 className="resultado__titulo" id={idTitulo} ref={titulo} tabIndex={-1}>
        {peloGuardrail ? "Não consigo ajudar com isso" : recusada ? "Sem base para responder"
          : verificacao?.recusa_parcial ? "Resposta parcial" : "Resposta do assistente"}
      </h2>

      <MetadadoResposta
        pipeline={resposta.pipeline}
        latencia_s={resposta.latencia_s}
        origem_fonte={origem}
      />

      {recusada ? (
        <EstadoRecusa
          motivo={peloGuardrail ? "guardrail" : peloPorteiro ? "porteiro" : "modelo"}
          frase={resposta.resposta}
          categoria={peloGuardrail ? resposta.veredito?.categoria : undefined}
        />
      ) : (
        <>
          {semEvidencia && <p className="aviso">Sem evidência documental para esta resposta.</p>}
          <div className="prosa resultado__texto">
            <Markdown texto={numerarCitacoes(resposta.resposta, citadas)} links={false} />
          </div>

          {ROTAS_DO_PLANO.has(resposta.diretiva?.rota ?? "") && (
            <p className="texto-menor">
              Para montar ou ajustar a sua semana, abra o <Link href="/plano">Planejamento</Link>.
            </p>
          )}

          {citadas.length > 0 ? (
            <section className="citadas" aria-labelledby={`${idTitulo}-citadas`}>
              <h3 id={`${idTitulo}-citadas`}>Citações verificadas</h3>
              <ol className="conversa__citacoes">
                {citadas.map((id) => (
                  <li key={id}>{rotulo(id, resposta.referencias ?? [], fontes)}</li>
                ))}
              </ol>
            </section>
          ) : null}

          {verificacao?.sem_citacao && fontes.length > 0 ? (
            <p className="texto-menor aviso">
              O modelo não citou a fonte. Os trechos consultados estão listados abaixo.
            </p>
          ) : null}

        </>
      )}

      {fontes.length > 0 && <FontesList fontes={fontes} referencias={resposta.referencias} origem_fonte={origem} />}

      <DetalhesTecnicos resposta={resposta} citadas={citadas} />
    </article>
  );
}
