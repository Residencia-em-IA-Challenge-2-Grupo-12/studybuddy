"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { BloqueioError } from "@/lib/veredito";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { EstadoBloqueio, causaDoBloqueio } from "@/modules/fluxo/components/EstadoBloqueio";
import { confirmarPlano, obterPlanoConfirmadoAtual, podeConfirmarPlano, recalcularPlano } from "@/modules/fluxo/service";
import type { RecalculoResposta } from "@/modules/fluxo/types";
import { descreverProcessamentoPlano } from "@/modules/plano/processamento";
import { segundaDaSemana } from "@/modules/plano/semana";

type EstadoAjuste =
  | "verificando"
  | "sem-plano"
  | "mantido"
  | "ajuste"
  | "recusado"
  | "erro";

export function RecalculoCheckin({ dataReferencia }: { dataReferencia: string }) {
  const router = useRouter();
  const semanaInicio = segundaDaSemana(dataReferencia);

  const [estado, setEstado] = useState<EstadoAjuste>("verificando");
  const [tentativa, setTentativa] = useState(0);
  const [proposta, setProposta] = useState<RecalculoResposta>();
  const [confirmando, setConfirmando] = useState(false);
  const [erro, setErro] = useState<unknown>();
  const [bloqueio, setBloqueio] = useState<BloqueioError>();
  const controleRef = useRef<AbortController | null>(null);

  useEffect(() => {
    const controle = new AbortController();
    controleRef.current = controle;
    setEstado("verificando");
    setErro(undefined);
    setBloqueio(undefined);
    setProposta(undefined);

    void (async () => {
      try {
        let planoAtual = await obterPlanoConfirmadoAtual(semanaInicio, controle.signal);
        if (!planoAtual) {
          planoAtual = await obterPlanoConfirmadoAtual(undefined, controle.signal);
        }
        if (controle.signal.aborted) return;

        if (!planoAtual) {
          setEstado("sem-plano");
          return;
        }

        const resultado = await recalcularPlano(
          "checkin",
          [],
          planoAtual.semana_inicio,
          controle.signal,
        );
        if (controle.signal.aborted) return;

        if (!resultado.plano_atual) {
          setEstado("sem-plano");
          return;
        }

        if (resultado.mudancas.length === 0) {
          setProposta(resultado);
          setEstado("mantido");
        } else {
          setProposta(resultado);
          setEstado("ajuste");
        }
      } catch (falha) {
        if (controle.signal.aborted || ehCancelamento(falha)) return;
        if (falha instanceof BloqueioError) {
          setBloqueio(falha);
          setEstado("erro");
        } else {
          setErro(falha);
          setEstado("erro");
        }
      }
    })();

    return () => {
      controle.abort();
      if (controleRef.current === controle) controleRef.current = null;
    };
  }, [semanaInicio, tentativa]);

  async function confirmarAjuste() {
    if (confirmando || !proposta?.plano.proposta || !podeConfirmarPlano(proposta.plano)) return;
    setConfirmando(true);
    setErro(undefined);
    setBloqueio(undefined);
    try {
      const resultado = await confirmarPlano(proposta.plano.proposta);
      if (!resultado.confirmado) throw new Error("Plano não confirmado");
      router.push("/hoje?checkin=ajustado");
    } catch (falha) {
      if (falha instanceof BloqueioError) setBloqueio(falha);
      else setErro(falha);
      setConfirmando(false);
    }
  }

  function manterOriginal() {
    setProposta(undefined);
    setErro(undefined);
    setBloqueio(undefined);
    setEstado("recusado");
  }

  const processamento = descreverProcessamentoPlano(proposta?.plano, MODO);

  return (
    <section className="checkin__cartao" aria-labelledby="checkin-recalculo" aria-busy={estado === "verificando" || confirmando}>
      <h2 id="checkin-recalculo">
        {estado === "ajuste"
          ? "Propomos um ajuste"
          : estado === "mantido" || estado === "recusado"
            ? "Plano mantido"
            : "Planejamento da semana"}
      </h2>

      {estado === "verificando" && (
        <p role="status">Verificando se o seu plano precisa de ajuste com base neste check-in…</p>
      )}

      {estado === "sem-plano" && (
        <>
          <p className="secundario">Você ainda não tem um plano semanal confirmado. O check-in já foi salvo e será usado quando você gerar o plano.</p>
          <div className="acoes">
            <Link className="botao botao--principal" href="/plano">Gerar plano da semana</Link>
            <Link className="botao" href="/hoje">Ir para Hoje</Link>
          </div>
        </>
      )}

      {estado === "mantido" && (
        <>
          <p role="status">Seu check-in de hoje é compatível com o plano atual. Nenhuma alteração foi necessária.</p>
          <div className="acoes">
            <Link className="botao botao--principal" href="/hoje">Voltar para Hoje</Link>
            <Link className="botao" href="/plano">Ver planejamento</Link>
          </div>
        </>
      )}

      {estado === "recusado" && (
        <>
          <p role="status">Seu plano original foi mantido sem alterações.</p>
          <div className="acoes">
            <Link className="botao botao--principal" href="/hoje">Voltar para Hoje</Link>
            <Link className="botao" href="/plano">Ver planejamento</Link>
          </div>
        </>
      )}

      {estado === "ajuste" && proposta && (
        <>
          <p className="secundario">
            Seu plano original continua valendo até você confirmar esta proposta.
          </p>

          {processamento && (
            <div className="nota-processamento" role="status">
              <strong>{processamento.rotulo}</strong>
              <p className="texto-menor secundario">{processamento.detalhe}</p>
            </div>
          )}

          {proposta.mudancas.length > 0 && (
            <ul>
              {proposta.mudancas.map((mudanca, i) => (
                <li key={i}>{mudanca}</li>
              ))}
            </ul>
          )}

          {proposta.plano.proposta && proposta.plano.proposta.blocos.length > 0 && (
            <details>
              <summary>Ver blocos propostos ({proposta.plano.proposta.blocos.length})</summary>
              <ul>
                {proposta.plano.proposta.blocos.map((bloco) => (
                  <li key={bloco.id}>
                    <time dateTime={bloco.dia}>
                      {bloco.dia.slice(8, 10)}/{bloco.dia.slice(5, 7)}
                    </time>
                    {" · "}
                    {bloco.inicio.slice(0, 5)}–{bloco.fim.slice(0, 5)} · {bloco.disciplina}
                  </li>
                ))}
              </ul>
            </details>
          )}

          {!podeConfirmarPlano(proposta.plano) && (
            <div className="falha falha--bloco" role="alert">
              <p className="falha__mensagem">A proposta precisa de ajustes. O plano confirmado permanece ativo.</p>
              {proposta.plano.validacao?.violacoes.map((violacao, i) => (
                <p key={i} className="falha__mensagem">{violacao.mensagem}</p>
              ))}
            </div>
          )}

          <div className="acoes">
            <button
              type="button"
              className="botao botao--principal"
              onClick={() => { void confirmarAjuste(); }}
              disabled={confirmando || !podeConfirmarPlano(proposta.plano)}
            >
              {confirmando ? "Salvando ajuste…" : "Ver o dia atualizado"}
            </button>
            <button
              type="button"
              className="botao"
              disabled={confirmando}
              onClick={manterOriginal}
            >
              Manter plano original
            </button>
          </div>
        </>
      )}

      {bloqueio && <EstadoBloqueio frase={bloqueio.mensagem} causa={causaDoBloqueio(bloqueio.categoria, "pedido")} />}

      {erro !== undefined && (
        <AvisoErro
          titulo={
            estado === "ajuste"
              ? "Não foi possível confirmar o ajuste — seu plano original continua salvo"
              : "Check-in salvo, mas não foi possível verificar ajustes no plano"
          }
          erro={erro}
          mensagem={
            estado === "ajuste"
              ? "Tente novamente ou mantenha o plano original."
              : "Seu check-in já está registrado e seu plano original não foi alterado."
          }
          tentarNovamente={estado === "erro" ? () => setTentativa((n) => n + 1) : undefined}
          rotuloTentativa="Tentar verificar novamente"
          acoes={<Link className="botao" href="/hoje">Ir para Hoje</Link>}
        />
      )}
    </section>
  );
}
