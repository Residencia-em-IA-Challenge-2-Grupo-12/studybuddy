"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";

import { ehCancelamento } from "@/lib/api";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { obterPlanoConfirmadoAtual } from "@/modules/fluxo/service";
import type { PlanoConfirmadoSalvo } from "@/modules/fluxo/types";
import { PainelPrazos } from "./PainelPrazos";
import {
  carregarPrazos,
  excluirCompromisso,
  listarCompromissos,
  salvarCompromisso,
  type Compromisso,
  type Prazo,
} from "./service";
import "./compromissos.css";

const dias = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"];
const horaCompleta = (hora: string) => (hora.length === 5 ? `${hora}:00` : hora);

type Acao = { tipo: "criar" } | { tipo: "editar" | "remover"; item: Compromisso };

function minutosIntervalo(inicio: string, fim: string): number {
  const [hi, mi] = inicio.split(":").map(Number);
  const [hf, mf] = fim.split(":").map(Number);
  const diff = (hf * 60 + mf) - (hi * 60 + mi);
  return Number.isFinite(diff) && diff > 0 ? diff : 0;
}

function diaDaSemanaIso(iso: string): number {
  const data = new Date(`${iso}T00:00:00Z`);
  return (data.getUTCDay() + 6) % 7;
}

function dataLocalIso(): string {
  const agora = new Date();
  const dois = (n: number) => String(n).padStart(2, "0");
  return `${agora.getFullYear()}-${dois(agora.getMonth() + 1)}-${dois(agora.getDate())}`;
}

function formatarHoras(minutos: number): string {
  const h = Math.floor(minutos / 60);
  const m = minutos % 60;
  if (h === 0) return `${m} min`;
  return m === 0 ? `${h}h` : `${h}h ${m}min`;
}

type ResumoDiaCheio = {
  indice: number;
  nome: string;
  minutosCompromissos: number;
  minutosEstudo: number;
  totalMinutos: number;
  prazos: number;
};

function calcularDiasCheios(
  compromissos: Compromisso[],
  plano: PlanoConfirmadoSalvo | null,
  prazos: Prazo[],
): ResumoDiaCheio[] {
  const carga = Array.from({ length: 7 }, (_, indice) => ({
    indice,
    nome: dias[indice],
    minutosCompromissos: 0,
    minutosEstudo: 0,
    itens: 0,
    prazos: 0,
  }));

  for (const item of compromissos) {
    const duracao = minutosIntervalo(item.inicio, item.fim);
    for (const dia of item.dias_semana) {
      if (dia >= 0 && dia <= 6) {
        carga[dia].minutosCompromissos += duracao;
        carga[dia].itens += 1;
      }
    }
  }

  for (const bloco of plano?.proposta.blocos ?? []) {
    const dia = diaDaSemanaIso(bloco.dia);
    const duracao = minutosIntervalo(bloco.inicio, bloco.fim);
    if (dia >= 0 && dia <= 6) {
      carga[dia].minutosEstudo += duracao;
      carga[dia].itens += 1;
    }
  }

  for (const prazo of prazos) {
    const dia = diaDaSemanaIso(prazo.prazo);
    if (dia >= 0 && dia <= 6) {
      carga[dia].prazos += 1;
    }
  }

  return carga
    .map((dia) => ({
      indice: dia.indice,
      nome: dia.nome,
      minutosCompromissos: dia.minutosCompromissos,
      minutosEstudo: dia.minutosEstudo,
      totalMinutos: dia.minutosCompromissos + dia.minutosEstudo,
      prazos: dia.prazos,
      itens: dia.itens,
    }))
    .filter(
      (dia) =>
        dia.totalMinutos >= 480 ||
        (dia.itens >= 4 && dia.totalMinutos >= 300) ||
        (dia.prazos >= 2 && dia.totalMinutos >= 240),
    );
}

function CompromissosFixos({
  itens,
  carregando,
  erroLista,
  recarregar,
  aoMudar,
}: {
  itens: Compromisso[] | undefined;
  carregando: boolean;
  erroLista: unknown;
  recarregar: () => void;
  aoMudar: (updater: (atual: Compromisso[] | undefined) => Compromisso[] | undefined) => void;
}) {
  const [acao, setAcao] = useState<Acao>();
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState<unknown>();
  const [aviso, setAviso] = useState("");
  const dialogo = useRef<HTMLDialogElement>(null);
  const operacao = useRef(false);
  const titulo = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (acao && dialogo.current && !dialogo.current.open) dialogo.current.showModal();
  }, [acao]);

  function abrir(nova: Acao) {
    setErro(undefined);
    setAviso("");
    setAcao(nova);
  }

  async function enviar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    if (!acao || operacao.current) return;
    const campos = new FormData(evento.currentTarget);
    const dados = {
      titulo: String(campos.get("titulo") ?? "").trim(),
      dias_semana: campos.getAll("dia").map(Number),
      inicio: String(campos.get("inicio") ?? ""),
      fim: String(campos.get("fim") ?? ""),
    };
    if (acao.tipo !== "remover") {
      if (!dados.titulo || !dados.dias_semana.length) {
        setErro("Informe um título e selecione pelo menos um dia da semana.");
        return;
      }
      if (!dados.inicio || !dados.fim || horaCompleta(dados.inicio) >= horaCompleta(dados.fim)) {
        setErro("O início deve ser anterior ao fim no mesmo dia.");
        return;
      }
    }
    operacao.current = true;
    setOcupado(true);
    setErro(undefined);
    try {
      if (acao.tipo === "remover") {
        const id = acao.item.id;
        await excluirCompromisso(id);
        aoMudar((lista) => lista?.filter((it) => it.id !== id));
        setAviso("Compromisso removido.");
      } else {
        const salvo = await salvarCompromisso(dados, acao.tipo === "editar" ? acao.item.id : undefined);
        aoMudar((lista) =>
          acao.tipo === "criar"
            ? [...(lista ?? []), salvo]
            : lista?.map((it) => (it.id === salvo.id ? salvo : it)),
        );
        setAviso(acao.tipo === "criar" ? "Compromisso cadastrado." : "Compromisso atualizado.");
      }
      dialogo.current?.close();
      if (acao.tipo === "remover") titulo.current?.focus();
    } catch (falha) {
      setErro(falha);
    } finally {
      operacao.current = false;
      setOcupado(false);
    }
  }

  const editado = acao?.tipo === "editar" ? acao.item : undefined;

  return (
    <section className="agenda-cartao" aria-labelledby="fixos">
      <div className="agenda-cabecalho">
        <h2 id="fixos" tabIndex={-1} ref={titulo}>Compromissos fixos</h2>
        <button
          className="botao botao--principal"
          type="button"
          disabled={carregando && !itens}
          onClick={() => abrir({ tipo: "criar" })}
        >
          Novo compromisso
        </button>
      </div>
      {aviso && <p role="status">{aviso}</p>}
      {erroLista !== undefined && (
        <AvisoErro
          titulo={itens ? "Não foi possível atualizar os compromissos — exibindo lista carregada" : "Não foi possível carregar os compromissos"}
          erro={erroLista}
          mensagem="Não foi possível carregar os compromissos."
          tentarNovamente={recarregar}
          desabilitarTentativa={carregando}
        />
      )}
      {carregando && !itens ? (
        <p role="status">Carregando compromissos…</p>
      ) : itens && itens.length === 0 ? (
        <p className="secundario">Nenhum compromisso fixo cadastrado.</p>
      ) : itens ? (
        <ul className="agenda-lista">
          {itens.map((item) => (
            <li className="agenda-item" key={item.id}>
              <div>
                <h3>{item.titulo}</h3>
                <p className="secundario">{item.dias_semana.map((dia) => dias[dia]).join(", ")}</p>
                <p className="texto-menor">
                  <time>{item.inicio.slice(0, 5)}</time>–<time>{item.fim.slice(0, 5)}</time> · Toda semana
                </p>
              </div>
              <div className="acoes">
                <button className="botao" type="button" onClick={() => abrir({ tipo: "editar", item })}>
                  Editar<span className="sr-only"> {item.titulo}</span>
                </button>
                <button className="botao" type="button" onClick={() => abrir({ tipo: "remover", item })}>
                  Remover<span className="sr-only"> {item.titulo}</span>
                </button>
              </div>
            </li>
          ))}
        </ul>
      ) : null}

      {acao && (
        <dialog
          className="agenda-dialogo"
          ref={dialogo}
          aria-labelledby="agenda-dialogo-titulo"
          onClose={() => setAcao(undefined)}
          onCancel={(evento) => {
            if (operacao.current) evento.preventDefault();
          }}
        >
          <form className="agenda-editor" onSubmit={(e) => { void enviar(e); }} aria-busy={ocupado}>
            <h2 id="agenda-dialogo-titulo">
              {acao.tipo === "remover" ? "Remover compromisso" : editado ? "Editar compromisso" : "Novo compromisso fixo"}
            </h2>
            {acao.tipo === "remover" ? (
              <p>Remover “{acao.item.titulo}” dos compromissos usados no planejamento?</p>
            ) : (
              <>
                <label className="campo__etiqueta">
                  Título
                  <input className="entrada" name="titulo" defaultValue={editado?.titulo} maxLength={160} required />
                </label>
                <fieldset className="agenda-dias">
                  <legend>Dias da semana</legend>
                  {dias.map((dia, indice) => (
                    <label key={dia}>
                      <input
                        type="checkbox"
                        name="dia"
                        value={indice}
                        defaultChecked={editado?.dias_semana.includes(indice)}
                      />
                      {dia}
                    </label>
                  ))}
                </fieldset>
                <div className="agenda-horarios">
                  <label className="campo__etiqueta">
                    Início
                    <input
                      className="entrada"
                      name="inicio"
                      type="time"
                      defaultValue={editado?.inicio.slice(0, 5)}
                      required
                    />
                  </label>
                  <label className="campo__etiqueta">
                    Fim
                    <input
                      className="entrada"
                      name="fim"
                      type="time"
                      defaultValue={editado?.fim.slice(0, 5)}
                      required
                    />
                  </label>
                </div>
              </>
            )}
            {erro !== undefined && (
              <AvisoErro erro={erro} mensagem="Não foi possível salvar a alteração. Tente novamente." />
            )}
            <div className="acoes">
              <button className="botao" type="button" disabled={ocupado} onClick={() => dialogo.current?.close()}>
                Cancelar
              </button>
              <button className="botao botao--principal" type="submit" disabled={ocupado}>
                {ocupado ? "Salvando…" : acao.tipo === "remover" ? "Confirmar remoção" : "Salvar compromisso"}
              </button>
            </div>
          </form>
        </dialog>
      )}
    </section>
  );
}

export function Compromissos() {
  const [itens, setItens] = useState<Compromisso[]>();
  const [plano, setPlano] = useState<PlanoConfirmadoSalvo | null>(null);
  const [prazosSemana, setPrazosSemana] = useState<Prazo[]>([]);
  const [carregando, setCarregando] = useState(true);
  const [erroLista, setErroLista] = useState<unknown>();
  const [tentativa, setTentativa] = useState(0);

  useEffect(() => {
    const controle = new AbortController();
    setCarregando(true);
    setErroLista(undefined);

    Promise.allSettled([
      listarCompromissos(controle.signal),
      obterPlanoConfirmadoAtual(undefined, controle.signal),
      carregarPrazos(dataLocalIso(), controle.signal),
    ])
      .then(([resComp, resPlano, resPrazos]) => {
        if (controle.signal.aborted) return;

        if (resComp.status === "fulfilled") {
          setItens(resComp.value);
          setErroLista(undefined);
        } else if (!ehCancelamento(resComp.reason)) {
          setErroLista(resComp.reason);
        }

        if (resPlano.status === "fulfilled") {
          setPlano(resPlano.value);
        }

        if (resPrazos.status === "fulfilled") {
          setPrazosSemana([...resPrazos.value.hoje, ...resPrazos.value.proximos]);
        }
      })
      .finally(() => {
        if (!controle.signal.aborted) setCarregando(false);
      });

    return () => controle.abort();
  }, [tentativa]);

  const diasCheios = useMemo(
    () => calcularDiasCheios(itens ?? [], plano, prazosSemana),
    [itens, plano, prazosSemana],
  );

  return (
    <div className="agenda-container">
      {diasCheios.length > 0 && (
        <section className="agenda-dia-cheio" role="status" aria-labelledby="titulo-dia-cheio">
          <div>
            <h2 id="titulo-dia-cheio">Dia cheio</h2>
            <p className="texto-menor">
              {diasCheios.length === 1
                ? "Encontramos um dia com carga elevada entre seus compromissos fixos e sessões confirmadas:"
                : "Encontramos dias com carga elevada entre seus compromissos fixos e sessões confirmadas:"}
            </p>
            <ul className="agenda-dia-cheio__lista">
              {diasCheios.map((dia) => (
                <li key={dia.indice}>
                  <strong>{dia.nome}:</strong> {formatarHoras(dia.totalMinutos)} ocupadas (
                  {formatarHoras(dia.minutosCompromissos)} de compromissos
                  {dia.minutosEstudo > 0 ? ` + ${formatarHoras(dia.minutosEstudo)} de estudo` : ""}
                  {dia.prazos > 0 ? ` · ${dia.prazos} prazo(s)` : ""})
                </li>
              ))}
            </ul>
          </div>
          <Link className="botao" href="/plano">Revisar planejamento</Link>
        </section>
      )}

      <div className="agenda-grade">
        <CompromissosFixos
          itens={itens}
          carregando={carregando}
          erroLista={erroLista}
          recarregar={() => setTentativa((n) => n + 1)}
          aoMudar={setItens}
        />
        <PainelPrazos />
      </div>
    </div>
  );
}
