"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

import { ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { PainelPrazos } from "./PainelPrazos";
import { excluirCompromisso, listarCompromissos, salvarCompromisso, type Compromisso } from "./service";
import "./compromissos.css";

const dias = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"];
const horaCompleta = (hora: string) => hora.length === 5 ? `${hora}:00` : hora;

type Acao = { tipo: "criar" } | { tipo: "editar" | "remover"; item: Compromisso };

function CompromissosFixos() {
  const [itens, setItens] = useState<Compromisso[]>();
  const [carregando, setCarregando] = useState(true);
  const [erroLista, setErroLista] = useState<unknown>();
  const [tentativa, setTentativa] = useState(0);
  const [acao, setAcao] = useState<Acao>();
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState<unknown>();
  const [aviso, setAviso] = useState("");
  const dialogo = useRef<HTMLDialogElement>(null);
  const operacao = useRef(false);
  const titulo = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    const controle = new AbortController();
    setCarregando(true);
    setErroLista(undefined);
    listarCompromissos(controle.signal)
      .then((lista) => {
        if (!controle.signal.aborted) {
          setItens(lista);
          setErroLista(undefined);
        }
      })
      .catch((falha: unknown) => {
        if (!controle.signal.aborted && !ehCancelamento(falha)) setErroLista(falha);
      })
      .finally(() => {
        if (!controle.signal.aborted) setCarregando(false);
      });
    return () => controle.abort();
  }, [tentativa]);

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
        setItens((lista) => lista?.filter((it) => it.id !== id));
        setAviso("Compromisso removido.");
      } else {
        const salvo = await salvarCompromisso(dados, acao.tipo === "editar" ? acao.item.id : undefined);
        setItens((lista) => acao.tipo === "criar" ? [...(lista ?? []), salvo] : lista?.map((it) => it.id === salvo.id ? salvo : it));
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
        <button className="botao botao--principal" type="button" disabled={carregando && !itens} onClick={() => abrir({ tipo: "criar" })}>
          Novo compromisso
        </button>
      </div>
      {aviso && <p role="status">{aviso}</p>}
      {erroLista !== undefined && (
        <AvisoErro
          titulo={itens ? "Não foi possível atualizar os compromissos — exibindo lista carregada" : "Não foi possível carregar os compromissos"}
          erro={erroLista}
          mensagem="Não foi possível carregar os compromissos."
          tentarNovamente={() => setTentativa((n) => n + 1)}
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
                <p className="texto-menor"><time>{item.inicio.slice(0, 5)}</time>–<time>{item.fim.slice(0, 5)}</time> · Toda semana</p>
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
        <dialog className="agenda-dialogo" ref={dialogo} aria-labelledby="agenda-dialogo-titulo" onClose={() => setAcao(undefined)}
          onCancel={(evento) => { if (operacao.current) evento.preventDefault(); }}>
          <form className="agenda-editor" onSubmit={enviar} aria-busy={ocupado}>
            <h2 id="agenda-dialogo-titulo">{acao.tipo === "remover" ? "Remover compromisso" : editado ? "Editar compromisso" : "Novo compromisso fixo"}</h2>
            {acao.tipo === "remover" ? (
              <p>Remover “{acao.item.titulo}” dos compromissos usados no planejamento?</p>
            ) : (
              <>
                <label className="campo__etiqueta">Título
                  <input className="entrada" name="titulo" defaultValue={editado?.titulo} maxLength={160} required />
                </label>
                <fieldset className="agenda-dias">
                  <legend>Dias da semana</legend>
                  {dias.map((dia, indice) => (
                    <label key={dia}><input type="checkbox" name="dia" value={indice} defaultChecked={editado?.dias_semana.includes(indice)} />{dia}</label>
                  ))}
                </fieldset>
                <div className="agenda-horarios">
                  <label className="campo__etiqueta">Início
                    <input className="entrada" name="inicio" type="time" step="any" defaultValue={editado?.inicio} required />
                  </label>
                  <label className="campo__etiqueta">Fim
                    <input className="entrada" name="fim" type="time" step="any" defaultValue={editado?.fim} required />
                  </label>
                </div>
              </>
            )}
            {erro !== undefined && (
              <AvisoErro
                erro={erro}
                mensagem="Não foi possível salvar a alteração. Tente novamente."
              />
            )}
            <div className="acoes">
              <button className="botao" type="button" disabled={ocupado} onClick={() => dialogo.current?.close()}>Cancelar</button>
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
  if (MODO !== "real") {
    return (
      <div className="aviso-servico" role="status">
        <strong>Agenda indisponível em modo mock</strong>
        <p className="texto-menor">
          Compromissos fixos e painel de prazos consultam os registros do estudante diretamente na API em modo real.
        </p>
      </div>
    );
  }
  return (
    <div className="agenda-grade">
      <CompromissosFixos />
      <PainelPrazos />
    </div>
  );
}
