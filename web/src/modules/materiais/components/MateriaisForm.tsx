"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import type { Material } from "@/modules/fluxo/types";
import { FluxoUploadConfirmacao } from "@/modules/multimodal/components/FluxoUploadConfirmacao";

import { prazoCurto, prazoVencido } from "../montagem";
import { excluirMaterial, listarMateriais, salvarMaterial } from "../service";
import "./materiais.css";

const vazio = { disciplina: "", titulo: "", carga: "baixa" as Material["carga"], horas: "", dificuldade: "3", prazo: "" };

export function MateriaisForm() {
  const { contexto, checkin, materiais, definir } = useFluxo();
  const real = MODO === "real";
  const [itens, setItens] = useState<Material[]>(() => real ? [] : materiais ?? contexto?.materiais ?? []);
  const [carregando, setCarregando] = useState(real);
  const [erroLista, setErroLista] = useState<unknown>();
  const [tentativa, setTentativa] = useState(0);
  const [campos, setCampos] = useState(vazio);
  const [editor, setEditor] = useState<"novo" | Material | null>(null);
  const [exclusao, setExclusao] = useState<Material | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState<unknown>();
  const [aviso, setAviso] = useState("");
  const operacao = useRef(false);
  const tituloEditor = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (!real) return;
    const controle = new AbortController();
    listarMateriais(controle.signal)
      .then((lista) => {
        if (controle.signal.aborted) return;
        setItens(lista);
        definir({ materiais: lista });
        setErroLista(undefined);
      })
      .catch((falha: unknown) => {
        if (!controle.signal.aborted && !ehCancelamento(falha)) setErroLista(falha);
      })
      .finally(() => {
        if (!controle.signal.aborted) setCarregando(false);
      });
    return () => controle.abort();
  }, [real, tentativa, definir]);

  useEffect(() => { if (editor) tituloEditor.current?.focus(); }, [editor]);

  function recarregar() {
    setCarregando(true);
    setErroLista(undefined);
    setTentativa((valor) => valor + 1);
  }

  function abrir(item?: Material) {
    setErro(undefined);
    setExclusao(null);
    setCampos(item ? {
      disciplina: item.disciplina, titulo: item.titulo, carga: item.carga,
      horas: String(item.horas_estimadas), dificuldade: String(item.dificuldade), prazo: item.prazo ?? "",
    } : vazio);
    setEditor(item ?? "novo");
  }

  async function executar(acao: () => Promise<void>) {
    if (operacao.current) return;
    operacao.current = true;
    setOcupado(true);
    setErro(undefined);
    setAviso("");
    try {
      await acao();
    } catch (falha) {
      setErro(falha);
    } finally {
      operacao.current = false;
      setOcupado(false);
    }
  }

  function atualizar(lista: Material[]) {
    setItens(lista);
    definir({ materiais: lista });
  }

  function salvar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    if (!editor) return;
    const disciplina = campos.disciplina.trim();
    const titulo = campos.titulo.trim();
    const horas = Number(campos.horas);
    if (!disciplina || !titulo || !Number.isFinite(horas) || horas <= 0 || horas > 200) {
      setErro("Informe disciplina, título e uma estimativa maior que zero e de até 200 horas.");
      return;
    }
    const id = editor === "novo" ? undefined : editor.id;
    const dados = {
      disciplina, titulo, carga: campos.carga, horas_estimadas: horas,
      dificuldade: Number(campos.dificuldade), prazo: campos.prazo || null,
    };
    void executar(async () => {
      const salvo = real ? await salvarMaterial(dados, id) : { ...dados, id: id ?? `m-${Date.now()}` };
      atualizar(id === undefined ? [...itens, salvo] : itens.map((item) => item.id === id ? salvo : item));
      setEditor(null);
      setAviso(id === undefined ? "Material adicionado." : "Material atualizado.");
      if (real) recarregar();
    });
  }

  function remover() {
    if (!exclusao) return;
    const id = exclusao.id;
    void executar(async () => {
      if (real) await excluirMaterial(id);
      atualizar(itens.filter((item) => item.id !== id));
      setExclusao(null);
      setAviso("Material removido.");
      if (real) recarregar();
    });
  }

  return (
    <div className="acervo">
      <section className="acervo__cartao" aria-labelledby="titulo-lista">
        <div className="acervo__cabecalho">
          <h2 id="titulo-lista">Seus materiais</h2>
          <div className="acoes">
            <a className="botao" href="#enviar">Enviar documento</a>
            <button className="botao botao--principal" type="button" disabled={ocupado || carregando} onClick={() => abrir()}>
              Cadastrar manualmente
            </button>
          </div>
        </div>
        {carregando && itens.length === 0 && <p role="status">Carregando materiais…</p>}
        {erroLista !== undefined && (
          <AvisoErro
            titulo={itens.length > 0 ? "Não foi possível atualizar a lista — exibindo materiais já carregados" : "Não foi possível carregar seus materiais"}
            erro={erroLista}
            mensagem="O serviço de materiais está indisponível. Tente novamente."
            tentarNovamente={recarregar}
            rotuloTentativa="Tentar carregar novamente"
            desabilitarTentativa={carregando}
          />
        )}
        {aviso && <p role="status">{aviso}</p>}
        {erro !== undefined && (
          <AvisoErro
            erro={erro}
            mensagem="O serviço de materiais está indisponível. Tente novamente."
          />
        )}

        {editor && (
          <form className="acervo__editor" onSubmit={salvar} aria-busy={ocupado}>
            <h3 ref={tituloEditor} tabIndex={-1}>{editor === "novo" ? "Cadastrar material" : "Editar material"}</h3>
            <div className="acervo__campos">
              <label className="campo__etiqueta">Disciplina
                <input required maxLength={120} className="entrada" value={campos.disciplina} onChange={(e) => setCampos({ ...campos, disciplina: e.target.value })} />
              </label>
              <label className="campo__etiqueta">Título do material
                <input required maxLength={200} className="entrada" value={campos.titulo} onChange={(e) => setCampos({ ...campos, titulo: e.target.value })} />
              </label>
              <label className="campo__etiqueta">Carga cognitiva
                <select className="entrada" value={campos.carga} onChange={(e) => setCampos({ ...campos, carga: e.target.value as Material["carga"] })}>
                  <option value="baixa">Baixa</option><option value="alta">Alta</option>
                </select>
              </label>
              <label className="campo__etiqueta">Horas estimadas
                <input type="number" inputMode="decimal" step="any" max={200} required className="entrada"
                  value={campos.horas} onChange={(e) => setCampos({ ...campos, horas: e.target.value })} />
              </label>
              <label className="campo__etiqueta">Dificuldade
                <select className="entrada" value={campos.dificuldade} onChange={(e) => setCampos({ ...campos, dificuldade: e.target.value })}>
                  {[1, 2, 3, 4, 5].map((nota) => <option key={nota} value={nota}>{nota}</option>)}
                </select>
              </label>
              <label className="campo__etiqueta">Prazo (opcional)
                <input type="date" className="entrada" value={campos.prazo} onChange={(e) => setCampos({ ...campos, prazo: e.target.value })} />
              </label>
            </div>
            {prazoVencido(campos.prazo) && (
              <p className="texto-menor aviso" role="status">Esse prazo já passou. Confira a data antes de salvar.</p>
            )}
            <div className="acoes">
              <button className="botao" type="button" disabled={ocupado} onClick={() => { setEditor(null); setErro(undefined); }}>Cancelar</button>
              <button className="botao botao--principal" type="submit" disabled={ocupado}>
                {ocupado ? "Salvando…" : editor === "novo" ? "Adicionar material" : "Salvar alteração"}
              </button>
            </div>
          </form>
        )}

        {!carregando && erroLista === undefined && itens.length === 0 && (
          <p className="secundario">Seu acervo está vazio. Cadastre um material ou envie um documento.</p>
        )}
        {itens.length > 0 && (
          <ul className="acervo__lista">
            {itens.map((item) => (
              <li key={item.id} className="acervo__item">
                <h3>{item.titulo}</h3>
                <p className="secundario">{item.disciplina}</p>
                <p className="texto-menor">Carga {item.carga} · {item.horas_estimadas.toLocaleString("pt-BR")} h · dificuldade {item.dificuldade}/5
                  {item.prazo && <> · prazo <time dateTime={item.prazo}>{prazoCurto(item.prazo)}</time>{prazoVencido(item.prazo) && " (vencido)"}</>}
                </p>
                {exclusao?.id === item.id ? (
                  <>
                    <p>Remover este material do acervo?</p>
                    <div className="acoes">
                      <button className="botao" type="button" disabled={ocupado} onClick={() => { setExclusao(null); setErro(undefined); }}>Cancelar remoção</button>
                      <button className="botao" type="button" disabled={ocupado} onClick={remover}>{ocupado ? "Removendo…" : "Confirmar remoção"}</button>
                    </div>
                  </>
                ) : (
                  <div className="acoes">
                    <button className="botao" type="button" disabled={ocupado || carregando} onClick={() => abrir(item)}>Editar<span className="sr-only"> {item.titulo}</span></button>
                    <button className="botao" type="button" disabled={ocupado || carregando} onClick={() => {
                      setEditor(null); setErro(undefined); setExclusao(item);
                    }}>Remover<span className="sr-only"> {item.titulo}</span></button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        {itens.length > 0 && contexto && checkin && !carregando && erroLista === undefined && (
          <Link className="botao botao--principal" href="/plano" onClick={() => definir({ materiais: itens })}>Continuar para o plano</Link>
        )}
      </section>
      <FluxoUploadConfirmacao
        aoAbrirManual={() => abrir()}
        aoSalvar={(novos) => {
          if (real) recarregar();
          else atualizar([...new Map([...itens, ...novos].map((item) => [item.id, item])).values()]);
        }}
      />
    </div>
  );
}
