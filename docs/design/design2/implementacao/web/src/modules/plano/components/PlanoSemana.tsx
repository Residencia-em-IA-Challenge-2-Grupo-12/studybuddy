"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { MODO } from "@/lib/modo";
import { BloqueioError } from "@/lib/veredito";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { EstadoBloqueio, causaDoBloqueio } from "@/modules/fluxo/components/EstadoBloqueio";
import { carregarPlano } from "@/modules/fluxo/service";
import type { BlocoEstudo, PlanoResposta } from "@/modules/fluxo/types";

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

/** Nome legível para a fonte técnica da fixture, sem inventar citação. */
function nomeDaFonte(fonte: string): string {
  return fonte
    .replace(/\.txt$/i, "")
    .replace(/^artigo[_-]?(\d+)[_-]?/i, (_, numero: string) => `Artigo ${Number(numero)} · `)
    .replace(/_/g, " ");
}

function justificativaDoBloco(bloco: BlocoEstudo): string {
  if (bloco.justificativa?.trim()) return bloco.justificativa;
  return `Bloco de ${bloco.disciplina} com ${bloco.tecnica}, colocado neste horário para aproveitar o seu pico de energia e manter uma pausa de ${bloco.pausa_min} min depois.`;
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
  const [manterReducao, setManterReducao] = useState(false);
  const [cenario, setCenario] = useState("valida");
  const [blocoSelecionado, setBlocoSelecionado] = useState<BlocoEstudo | null>(null);

  useEffect(() => {
    try {
      setCenario(window.localStorage.getItem("studybuddy.cenario") ?? "valida");
    } catch {
      // sem localStorage, fica o cenário padrão
    }
  }, []);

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
  const reducao = proposta.modo === "reducao_danos";
  const dias = diasDaSemana(proposta.semana_inicio);
  const porDia = new Map<string, BlocoEstudo[]>();
  for (const bloco of proposta.blocos) {
    porDia.set(bloco.dia, [...(porDia.get(bloco.dia) ?? []), bloco]);
  }

  // Id que não está nos materiais do estudante (ex.: fixture do mock) não aparece cru na tela.
  const tituloDoMaterial = (id: string) =>
    materiais?.find((material) => material.id === id)?.titulo ?? "Material que não está na sua lista";

  function trocarCenario(nome: string) {
    try {
      window.localStorage.setItem("studybuddy.cenario", nome);
    } catch {
      // sem persistência, o recarregamento não muda o cenário
    }
    window.location.reload();
  }

  return (
    <div className="plano">
      {MODO === "mock" ? (
        <>
          <p className="texto-menor secundario" role="note">
            Plano de exemplo (modo mock): a grade não é calculada a partir do que você informou.
          </p>
          <nav className="estados-plano" aria-label="Estados de demonstração do plano">
            <span className="texto-menor secundario">Estados de demonstração:</span>
            <button type="button" aria-pressed={cenario === "valida"} onClick={() => trocarCenario("valida")}>
              Normal
            </button>
            <button
              type="button"
              aria-pressed={cenario === "reducao_danos"}
              onClick={() => trocarCenario("reducao_danos")}
            >
              Redução de danos
            </button>
            <button
              type="button"
              aria-pressed={cenario === "reprovado"}
              onClick={() => trocarCenario("reprovado")}
            >
              Reprovado
            </button>
          </nav>
        </>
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

      {reducao && !manterReducao && !confirmado ? (
        <section className="plano__estado plano__estado--reducao" aria-labelledby="titulo-reducao">
          <h2 id="titulo-reducao" className="plano__subtitulo">
            Redução de danos
          </h2>
          <p className="texto-menor">
            A carga foi reduzida para caber na semana. {proposta.fora_da_grade.length} materiais
            ficaram fora da grade.
          </p>
          <div className="plano__acoes">
            <button type="button" className="botao botao--principal" onClick={() => setConfirmado(true)}>
              Aceitar ajuste
            </button>
            <button type="button" className="botao botao--secundario" onClick={() => setManterReducao(true)}>
              Manter plano
            </button>
          </div>
        </section>
      ) : null}

      {manterReducao ? (
        <p className="aviso-texto" role="status">
          Plano mantido como estava. O check-in de hoje não alterou a grade.
        </p>
      ) : null}

      <section aria-labelledby="titulo-grade">
        <h2 id="titulo-grade" className="plano__subtitulo">
          Semana de {rotuloDoDia(proposta.semana_inicio)}
        </h2>
        <p className="texto-menor secundario">
          {proposta.blocos.length} blocos
          {reducao ? " · modo redução de danos" : ""}
          <span className="plano__dica"> · clique em um bloco para ver o motivo.</span>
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
                        <button
                          type="button"
                          className="bloco__botao"
                          onClick={() => setBlocoSelecionado(bloco)}
                          aria-label={`Ver justificativa de ${bloco.disciplina} em ${rotuloDoDia(bloco.dia)}`}
                        >
                          <span className="bloco__hora">
                            {formatarHora(bloco.inicio)}–{formatarHora(bloco.fim)}
                          </span>
                          <span className="bloco__disciplina">{bloco.disciplina}</span>
                          <span className="bloco__tecnica texto-menor secundario">{bloco.tecnica}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            );
          })}
        </div>
      </section>

      {blocoSelecionado ? (
        <section className="plano__justificativa" aria-labelledby="titulo-justificativa">
          <div className="plano__justificativa-topo">
            <h2 id="titulo-justificativa" className="plano__subtitulo">
              Por que {blocoSelecionado.disciplina} neste horário?
            </h2>
            <button type="button" className="link-botao" onClick={() => setBlocoSelecionado(null)}>
              Fechar
            </button>
          </div>
          <p className="texto-menor">
            <strong>
              {rotuloDoDia(blocoSelecionado.dia)}, {formatarHora(blocoSelecionado.inicio)}–
              {formatarHora(blocoSelecionado.fim)}.
            </strong>{" "}
            {justificativaDoBloco(blocoSelecionado)}
          </p>
          {blocoSelecionado.fontes?.length ? (
            <p className="bloco__fonte">
              Fontes: {blocoSelecionado.fontes.map(nomeDaFonte).join(" · ")}
            </p>
          ) : (
            <p className="bloco__fonte">Sem fonte registrada neste bloco.</p>
          )}
        </section>
      ) : null}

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
          <div className="plano__acoes" style={{ marginTop: "1rem" }}>
            <Link className="botao botao--secundario" href="/materiais">
              Ajustar materiais
            </Link>
            <button
              type="button"
              className="botao botao--secundario"
              onClick={() => trocarCenario("reducao_danos")}
            >
              Ver redução proposta
            </button>
          </div>
        </section>
      ) : null}

      {confirmado ? (
        <p className="plano__estado plano__estado--confirmado" role="status">
          Plano confirmado.
        </p>
      ) : (
        <div className="acoes">
          <button
            type="button"
            className="botao botao--principal"
            disabled={reprovado || (reducao && !manterReducao)}
            onClick={() => setConfirmado(true)}
          >
            Confirmar plano
          </button>
          <button type="button" className="botao botao--secundario" onClick={() => window.print()}>
            Imprimir
          </button>
        </div>
      )}

      <p className="plano__nota">Não sincroniza com o Google Calendar.</p>
    </div>
  );
}
