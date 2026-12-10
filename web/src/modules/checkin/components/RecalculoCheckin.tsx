"use client";

import { useEffect, useRef, useState } from "react";

import { ApiError, ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { BloqueioError } from "@/lib/veredito";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { EstadoBloqueio, causaDoBloqueio } from "@/modules/fluxo/components/EstadoBloqueio";
import { confirmarPlano, obterPlanoConfirmado, podeConfirmarPlano, recalcularPlano } from "@/modules/fluxo/service";
import type { RecalculoResposta } from "@/modules/fluxo/types";
import { descreverProcessamentoPlano } from "@/modules/plano/processamento";
import { segundaDaSemana } from "@/modules/plano/semana";

export function RecalculoCheckin({ dataReferencia }: { dataReferencia: string }) {
  const semanaInicio = segundaDaSemana(dataReferencia);
  const [disponibilidade, setDisponibilidade] = useState<"carregando" | "sem-plano" | "disponivel" | "erro">("carregando");
  const [erroConsulta, setErroConsulta] = useState<unknown>();
  const [tentativa, setTentativa] = useState(0);
  const [proposta, setProposta] = useState<RecalculoResposta>();
  const [acao, setAcao] = useState<"recalcular" | "confirmar">();
  const [erro, setErro] = useState<unknown>();
  const [bloqueio, setBloqueio] = useState<BloqueioError>();
  const [aviso, setAviso] = useState("");
  const [confirmado, setConfirmado] = useState(false);
  const controleRecalculo = useRef<AbortController | null>(null);

  useEffect(() => {
    const controle = new AbortController();
    obterPlanoConfirmado(semanaInicio, controle.signal)
      .then(() => {
        if (!controle.signal.aborted) {
          setErroConsulta(undefined);
          setDisponibilidade("disponivel");
        }
      })
      .catch((falha: unknown) => {
        if (controle.signal.aborted || ehCancelamento(falha)) return;
        if (falha instanceof ApiError && falha.status === 404) {
          setErroConsulta(undefined);
          setDisponibilidade("sem-plano");
        } else {
          setErroConsulta(falha);
          setDisponibilidade("erro");
        }
      });
    return () => {
      controle.abort();
      controleRecalculo.current?.abort();
    };
  }, [semanaInicio, tentativa]);

  async function consultarProposta() {
    if (acao) return;
    const controle = new AbortController();
    controleRecalculo.current = controle;
    setAcao("recalcular");
    setErro(undefined);
    setBloqueio(undefined);
    setAviso("");
    try {
      const resultado = await recalcularPlano("checkin", [], semanaInicio, controle.signal);
      if (controle.signal.aborted) return;
      if (!resultado.plano_atual) {
        setDisponibilidade("sem-plano");
      } else {
        setProposta(resultado);
      }
    } catch (falha) {
      if (controle.signal.aborted || ehCancelamento(falha)) {
        setAviso("Recálculo cancelado. O plano confirmado continua valendo.");
        return;
      }
      if (falha instanceof BloqueioError) setBloqueio(falha);
      else setErro(falha);
    } finally {
      if (controleRecalculo.current === controle) {
        controleRecalculo.current = null;
        setAcao(undefined);
      }
    }
  }

  function cancelarRecalculo() {
    if (!controleRecalculo.current) return;
    controleRecalculo.current.abort();
    controleRecalculo.current = null;
    setAcao(undefined);
    setAviso("Recálculo cancelado. O plano confirmado continua valendo.");
  }

  async function aceitarProposta() {
    if (acao || !proposta?.plano.proposta || !podeConfirmarPlano(proposta.plano)) return;
    setAcao("confirmar");
    setErro(undefined);
    setBloqueio(undefined);
    try {
      const resultado = await confirmarPlano(proposta.plano.proposta);
      if (!resultado.confirmado) throw new Error("Plano não confirmado");
      setConfirmado(true);
      setProposta(undefined);
      setAviso("Plano atualizado e salvo no StudyBuddy.");
    } catch (falha) {
      if (falha instanceof BloqueioError) setBloqueio(falha);
      else setErro(falha);
    } finally {
      setAcao(undefined);
    }
  }

  const processamento = descreverProcessamentoPlano(proposta?.plano, MODO);

  return (
    <section className="checkin__cartao" aria-labelledby="checkin-recalculo">
      <h2 id="checkin-recalculo">Planejamento da semana</h2>
      {disponibilidade === "carregando" && <p role="status">Verificando se você tem um plano confirmado…</p>}
      {disponibilidade === "sem-plano" && <p className="secundario">Você ainda não tem um plano confirmado para esta semana.</p>}
      {disponibilidade === "erro" && (
        <AvisoErro
          titulo="Não foi possível verificar seu plano — o check-in já está salvo"
          erro={erroConsulta}
          mensagem="Não foi possível verificar seu plano. O check-in está salvo."
          tentarNovamente={() => {
            setDisponibilidade("carregando");
            setTentativa(tentativa + 1);
          }}
          rotuloTentativa="Tentar consultar o plano"
        />
      )}
      {disponibilidade === "disponivel" && !proposta && !confirmado && (
        <>
          <p className="secundario">Você pode pedir uma proposta de ajuste com o check-in de hoje.</p>
          <div className="acoes">
            <button type="button" className="botao" onClick={consultarProposta} disabled={!!acao}>
              {acao === "recalcular" ? "Recalculando…" : "Recalcular com este check-in"}
            </button>
            {acao === "recalcular" && (
              <button type="button" className="botao" onClick={cancelarRecalculo}>Cancelar</button>
            )}
          </div>
        </>
      )}
      {proposta && (
        <>
          <h3>Proposta de ajuste</h3>
          <p className="secundario">Seu plano confirmado continua valendo até você aceitar a proposta.</p>
          {processamento && (
            <div className="nota-processamento" role="status">
              <strong>{processamento.rotulo}</strong>
              <p className="texto-menor secundario">{processamento.detalhe}</p>
            </div>
          )}
          {proposta.mudancas.length > 0 && <ul>{proposta.mudancas.map((mudanca, i) => <li key={i}>{mudanca}</li>)}</ul>}
          {proposta.plano.proposta && proposta.plano.proposta.blocos.length > 0 && (
            <details>
              <summary>Ver blocos propostos</summary>
              <ul>
                {proposta.plano.proposta.blocos.map((bloco) => (
                  <li key={bloco.id}>
                    <time dateTime={bloco.dia}>{bloco.dia.slice(8, 10)}/{bloco.dia.slice(5, 7)}</time>
                    {" · "}{bloco.inicio.slice(0, 5)}–{bloco.fim.slice(0, 5)} · {bloco.disciplina}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {!podeConfirmarPlano(proposta.plano) ? (
            <div className="falha falha--bloco" role="alert">
              <p className="falha__mensagem">A proposta precisa de ajustes. O plano confirmado permanece ativo.</p>
              {proposta.plano.validacao?.violacoes.map((violacao, i) => <p key={i} className="falha__mensagem">{violacao.mensagem}</p>)}
            </div>
          ) : null}
          <div className="acoes">
            <button type="button" className="botao" disabled={!!acao} onClick={() => {
              setProposta(undefined);
              setErro(undefined);
              setBloqueio(undefined);
              setAviso("Seu plano confirmado foi mantido.");
            }}>Manter plano atual</button>
            <button type="button" className="botao botao--principal" onClick={aceitarProposta}
              disabled={!!acao || !podeConfirmarPlano(proposta.plano)}>
              {acao === "confirmar" ? "Confirmando…" : "Usar esta proposta"}
            </button>
          </div>
        </>
      )}
      {aviso && <p role="status">{aviso}</p>}
      {bloqueio && <EstadoBloqueio frase={bloqueio.mensagem} causa={causaDoBloqueio(bloqueio.categoria, "pedido")} />}
      {erro !== undefined && (
        <AvisoErro
          titulo={proposta ? "Não foi possível confirmar a proposta — ela permanece disponível abaixo" : "Não foi possível recalcular — o plano atual continua valendo"}
          erro={erro}
          mensagem={proposta ? "Não foi possível confirmar a proposta. Tente novamente." : "Não foi possível recalcular o plano agora. O plano atual continua valendo."}
        />
      )}
    </section>
  );
}
