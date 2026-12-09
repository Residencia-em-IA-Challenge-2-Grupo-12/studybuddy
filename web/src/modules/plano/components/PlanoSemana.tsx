"use client";

import { useEffect, useState } from "react";

import { BloqueioError } from "@/lib/veredito";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { EstadoBloqueio, causaDoBloqueio } from "@/modules/fluxo/components/EstadoBloqueio";
import { carregarPlano, confirmarPlano, recalcularPlano } from "@/modules/fluxo/service";
import type { BlocoEstudo, PlanoResposta } from "@/modules/fluxo/types";

import { MODO } from "@/lib/modo";

import { Markdown } from "../Markdown";

/** "08:00:00" (pydantic) vira "08:00". */
function formatarHora(hora: string): string {
  return hora.length >= 5 ? hora.slice(0, 5) : hora;
}

const DIAS_CURTOS = ["dom", "seg", "ter", "qua", "qui", "sex", "sáb"];

/** Sete dias a partir de `semana_inicio`, em UTC para não depender do fuso de quem renderiza. */
function diasDaSemana(inicio: string): string[] {
  const base = new Date(`${inicio}T00:00:00Z`).getTime();
  if (Number.isNaN(base)) return [];
  return Array.from({ length: 7 }, (_, i) => new Date(base + i * 86_400_000).toISOString().slice(0, 10));
}

function rotuloDoDia(dia: string): string {
  const data = new Date(`${dia}T00:00:00Z`);
  const curto = DIAS_CURTOS[data.getUTCDay()] ?? "";
  const dd = String(data.getUTCDate()).padStart(2, "0");
  const mm = String(data.getUTCMonth() + 1).padStart(2, "0");
  return `${curto} ${dd}/${mm}`;
}

type Estado =
  | { tipo: "carregando" }
  | { tipo: "erro"; mensagem: string }
  | { tipo: "bloqueado"; bloqueio: BloqueioError }
  | { tipo: "pronto"; dados: PlanoResposta };

export function PlanoSemana() {
  const { materiais } = useFluxo();
  const [estado, setEstado] = useState<Estado>({ tipo: "carregando" });
  const [confirmado, setConfirmado] = useState(false);
  const [confirmando, setConfirmando] = useState(false);
  const [erroConfirmacao, setErroConfirmacao] = useState<string | null>(null);
  const [bloqueioConfirmacao, setBloqueioConfirmacao] = useState<BloqueioError | null>(null);
  // Recálculo ([8.7]): a proposta nova só substitui a atual se o estudante confirmar.
  const [recalculo, setRecalculo] = useState<{ mudancas: string[]; anterior: PlanoResposta } | null>(null);
  const [recalculando, setRecalculando] = useState(false);

  useEffect(() => {
    let ativo = true;
    carregarPlano()
      .then((dados) => {
        if (ativo) setEstado({ tipo: "pronto", dados });
      })
      .catch((exc) => {
        if (!ativo) return;
        if (exc instanceof BloqueioError) setEstado({ tipo: "bloqueado", bloqueio: exc });
        else
          setEstado({
            tipo: "erro",
            mensagem: exc instanceof Error ? exc.message : "Falha ao montar o plano.",
          });
      });
    return () => {
      ativo = false;
    };
  }, []);

  if (estado.tipo === "carregando") {
    return (
      <p className="secundario" role="status">
        Montando a sua semana.
      </p>
    );
  }

  if (estado.tipo === "erro") {
    return (
      <p className="falha" role="alert">
        {estado.mensagem}
      </p>
    );
  }

  if (estado.tipo === "bloqueado") {
    return (
      <EstadoBloqueio
        frase={estado.bloqueio.mensagem}
        causa={causaDoBloqueio(estado.bloqueio.categoria, "pedido")}
      />
    );
  }

  const { proposta, validacao, mensagem } = estado.dados;
  const reprovado = validacao.status === "REPROVADO";
  const dias = diasDaSemana(proposta.semana_inicio);
  const porDia = new Map<string, BlocoEstudo[]>();
  for (const bloco of proposta.blocos) {
    porDia.set(bloco.dia, [...(porDia.get(bloco.dia) ?? []), bloco]);
  }

  // Id que não está nos materiais do estudante (ex.: fixture do mock) não aparece cru na tela.
  const tituloDoMaterial = (id: string) =>
    materiais?.find((material) => material.id === id)?.titulo ?? "Material que não está na sua lista";

  async function confirmar() {
    if (reprovado || confirmando) return;
    setConfirmando(true);
    setErroConfirmacao(null);
    setBloqueioConfirmacao(null);
    try {
      const resultado = await confirmarPlano(proposta);
      if (resultado.confirmado) {
        setConfirmado(true);
        setRecalculo(null);
      }
      else setErroConfirmacao("O plano não foi confirmado. Tente confirmar de novo.");
    } catch (exc) {
      if (exc instanceof BloqueioError) setBloqueioConfirmacao(exc);
      else setErroConfirmacao(exc instanceof Error ? exc.message : "Não foi possível confirmar o plano.");
    } finally {
      setConfirmando(false);
    }
  }

  async function recalcular() {
    if (estado.tipo !== "pronto" || recalculando) return;
    setRecalculando(true);
    setErroConfirmacao(null);
    try {
      const r = await recalcularPlano("checkin");
      setRecalculo({ mudancas: r.mudancas, anterior: estado.dados });
      setEstado({ tipo: "pronto", dados: r.plano });
      setConfirmado(false);
    } catch (exc) {
      if (exc instanceof BloqueioError) setBloqueioConfirmacao(exc);
      else setErroConfirmacao(exc instanceof Error ? exc.message : "Não foi possível refazer o plano.");
    } finally {
      setRecalculando(false);
    }
  }

  function manterAtual() {
    if (!recalculo) return;
    setEstado({ tipo: "pronto", dados: recalculo.anterior });
    setRecalculo(null);
    setConfirmado(true);
  }

  return (
    <div className="plano">
      {recalculo ? (
        <section className="plano__mensagem" aria-labelledby="titulo-mudancas">
          <h2 id="titulo-mudancas" className="plano__subtitulo">
            O que mudou nesta proposta
          </h2>
          <ul className="lista-simples">
            {recalculo.mudancas.map((mudanca, indice) => (
              <li key={indice}>{mudanca}</li>
            ))}
          </ul>
          <p className="texto-menor secundario">
            Seu plano confirmado continua valendo até você escolher usar este.
          </p>
        </section>
      ) : null}
      {MODO === "mock" ? (
        <p className="texto-menor secundario" role="note">
          Plano de exemplo (modo mock): a grade não é calculada a partir do que você informou.
        </p>
      ) : null}
      {mensagem ? (
        <section className="plano__mensagem" aria-labelledby="titulo-mensagem">
          <h2 id="titulo-mensagem" className="plano__subtitulo">
            Mensagem do mentor
          </h2>
          <div className="prosa mensagem">
            <Markdown texto={mensagem.markdown} />
          </div>
          <p className="texto-menor secundario">tom: {mensagem.tom}</p>
        </section>
      ) : null}

      <section aria-labelledby="titulo-grade">
        <h2 id="titulo-grade" className="plano__subtitulo">
          Semana de {rotuloDoDia(proposta.semana_inicio)}
        </h2>
        <p className="texto-menor secundario">
          {proposta.blocos.length} blocos
          {proposta.modo === "reducao_danos" ? " · modo redução de danos" : ""}
        </p>

        <div className="grade">
          {dias.map((dia) => {
            const blocos = porDia.get(dia) ?? [];
            return (
              <section key={dia} className="grade__dia">
                <h3 className="grade__rotulo">{rotuloDoDia(dia)}</h3>
                {blocos.length === 0 ? (
                  <p className="texto-menor secundario grade__vazio">—</p>
                ) : (
                  <ul className="grade__blocos">
                    {blocos.map((bloco) => (
                      <li key={bloco.id} className="bloco">
                        <p className="bloco__hora">
                          {formatarHora(bloco.inicio)}–{formatarHora(bloco.fim)}
                        </p>
                        <p className="bloco__disciplina">{bloco.disciplina}</p>
                        <p className="bloco__tecnica texto-menor secundario">{bloco.tecnica}</p>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            );
          })}
        </div>
      </section>

      {proposta.fora_da_grade.length > 0 ? (
        <section aria-labelledby="titulo-fora">
          <h2 id="titulo-fora" className="plano__subtitulo">
            Ficaram fora da grade
          </h2>
          <ul className="lista-simples">
            {proposta.fora_da_grade.map((id) => (
              <li key={id}>{tituloDoMaterial(id)}</li>
            ))}
          </ul>
        </section>
      ) : null}

      {reprovado ? (
        <section className="violacoes" aria-labelledby="titulo-violacoes">
          <h2 id="titulo-violacoes" className="plano__subtitulo">
            O plano precisa de ajuste
          </h2>
          <ul className="lista-simples">
            {validacao.violacoes.map((violacao, indice) => (
              <li key={indice}>
                {violacao.mensagem}
                {typeof violacao.excesso_min === "number" && violacao.excesso_min > 0
                  ? ` Cortar ${violacao.excesso_min} min.`
                  : ""}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {bloqueioConfirmacao ? (
        <EstadoBloqueio
          frase={bloqueioConfirmacao.mensagem}
          causa={causaDoBloqueio(bloqueioConfirmacao.categoria, "pedido")}
        />
      ) : null}

      {erroConfirmacao ? (
        <p className="falha" role="alert">
          {erroConfirmacao}
        </p>
      ) : null}

      <div className="acoes">
        {confirmado ? (
          <>
            <p className="texto-menor" role="status">
              {MODO === "mock"
                ? "Plano confirmado e salvo no StudyBuddy (modo mock). Nada é escrito no Google Calendar."
                : "Plano confirmado e salvo no StudyBuddy. Nada foi escrito no Google Calendar."}
            </p>
            <button type="button" className="botao" disabled={recalculando} onClick={recalcular}>
              {recalculando ? "Refazendo…" : "Refazer com meu check-in de hoje"}
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              className="botao botao--principal"
              disabled={reprovado || confirmando}
              onClick={confirmar}
            >
              {confirmando ? "Confirmando…" : recalculo ? "Usar este plano" : "Confirmar plano"}
            </button>
            {recalculo ? (
              <button type="button" className="botao" onClick={manterAtual}>
                Manter o plano atual
              </button>
            ) : null}
          </>
        )}
      </div>
    </div>
  );
}
