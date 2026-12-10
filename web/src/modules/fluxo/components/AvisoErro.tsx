"use client";

import type { ReactNode } from "react";

import { descreverFalha } from "@/lib/api";

type Props = {
  erro?: unknown;
  mensagem?: string;
  titulo?: string;
  tentarNovamente?: () => void;
  rotuloTentativa?: string;
  desabilitarTentativa?: boolean;
  acoes?: ReactNode;
};

/** Bloco compartilhado de erro técnico, validação ou indisponibilidade.
 *  Exibe apenas mensagens sanitizadas para o estudante, protocolo `request_id` quando disponível
 *  e ações de recuperação (nova tentativa, preenchimento manual, edição), sem expor dados brutos. */
export function AvisoErro({
  erro,
  mensagem,
  titulo,
  tentarNovamente,
  rotuloTentativa = "Tentar novamente",
  desabilitarTentativa = false,
  acoes,
}: Props) {
  if (!erro && !mensagem) return null;

  const info = erro !== undefined
    ? descreverFalha(erro, mensagem)
    : { mensagem: mensagem ?? "", requestId: null, recuperavel: false };

  if (!info.mensagem) return null;

  return (
    <div className="falha falha--bloco" role="alert">
      {titulo ? <strong className="falha__titulo">{titulo}</strong> : null}
      <p className="falha__mensagem">{info.mensagem}</p>
      {info.requestId ? (
        <p className="falha__detalhe texto-menor secundario">
          Código para suporte: <code>{info.requestId}</code>
        </p>
      ) : null}
      {tentarNovamente || acoes ? (
        <div className="falha__acoes">
          {tentarNovamente ? (
            <button
              type="button"
              className="botao"
              disabled={desabilitarTentativa}
              onClick={tentarNovamente}
            >
              {rotuloTentativa}
            </button>
          ) : null}
          {acoes}
        </div>
      ) : null}
    </div>
  );
}
