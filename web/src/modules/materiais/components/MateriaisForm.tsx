"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";

import { ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import type { Material } from "@/modules/fluxo/types";
import { FluxoUploadConfirmacao } from "@/modules/multimodal/components/FluxoUploadConfirmacao";

import { prazoCurto, prazoVencido } from "../montagem";
import {
  excluirDocumento,
  excluirMaterial,
  listarDocumentosMetadados,
  listarMateriais,
  salvarMaterial,
  type DocumentoMetadados,
} from "../service";
import "./materiais.css";

const vazio = { disciplina: "", titulo: "", carga: "baixa" as Material["carga"], horas: "", dificuldade: "3", prazo: "" };

function formatarDataDocumento(iso: string | null): string | null {
  if (!iso) return null;
  const data = new Date(iso);
  if (Number.isNaN(data.getTime())) return null;
  return data.toLocaleDateString("pt-BR");
}

export function MateriaisForm() {
  const { contexto, checkin, materiais, definir } = useFluxo();
  const real = MODO === "real";
  const [itens, setItens] = useState<Material[]>(() => (real ? [] : materiais ?? contexto?.materiais ?? []));
  const [documentos, setDocumentos] = useState<DocumentoMetadados[]>([]);
  const [carregando, setCarregando] = useState(true);
  const [erroLista, setErroLista] = useState<unknown>();
  const [erroDocs, setErroDocs] = useState<unknown>();
  const [tentativa, setTentativa] = useState(0);
  const [campos, setCampos] = useState(vazio);
  const [editor, setEditor] = useState<"novo" | Material | null>(null);
  const [exclusao, setExclusao] = useState<Material | null>(null);
  const [exclusaoDoc, setExclusaoDoc] = useState<DocumentoMetadados | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState<unknown>();
  const [aviso, setAviso] = useState("");
  const operacao = useRef(false);
  const tituloEditor = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    const controle = new AbortController();
    setCarregando(true);
    setErroLista(undefined);
    setErroDocs(undefined);

    Promise.allSettled([
      listarMateriais(controle.signal),
      listarDocumentosMetadados(controle.signal),
    ])
      .then(([resMat, resDocs]) => {
        if (controle.signal.aborted) return;

        if (resMat.status === "fulfilled") {
          setItens(resMat.value);
          definir({ materiais: resMat.value });
          setErroLista(undefined);
        } else if (!ehCancelamento(resMat.reason)) {
          setErroLista(resMat.reason);
        }

        if (resDocs.status === "fulfilled") {
          setDocumentos(resDocs.value);
          setErroDocs(undefined);
        } else if (!ehCancelamento(resDocs.reason)) {
          setErroDocs(resDocs.reason);
        }
      })
      .finally(() => {
        if (!controle.signal.aborted) setCarregando(false);
      });

    return () => controle.abort();
  }, [tentativa, definir]);

  useEffect(() => {
    if (editor) tituloEditor.current?.focus();
  }, [editor]);

  const gruposPorDisciplina = useMemo(() => {
    const mapa = new Map<string, Material[]>();
    for (const item of itens) {
      const chave = item.disciplina.trim() || "Sem disciplina";
      const lista = mapa.get(chave) ?? [];
      lista.push(item);
      mapa.set(chave, lista);
    }
    return [...mapa.entries()]
      .sort(([a], [b]) => a.localeCompare(b, "pt-BR"))
      .map(([disciplina, lista]) => ({
        disciplina,
        itens: lista,
        totalHoras: lista.reduce((acc, m) => acc + m.horas_estimadas, 0),
      }));
  }, [itens]);

  const mapaMateriaisPorId = useMemo(() => new Map(itens.map((m) => [m.id, m])), [itens]);

  function recarregar() {
    setCarregando(true);
    setErroLista(undefined);
    setErroDocs(undefined);
    setTentativa((valor) => valor + 1);
  }

  function abrir(item?: Material) {
    setErro(undefined);
    setExclusao(null);
    setExclusaoDoc(null);
    setCampos(
      item
        ? {
            disciplina: item.disciplina,
            titulo: item.titulo,
            carga: item.carga,
            horas: String(item.horas_estimadas),
            dificuldade: String(item.dificuldade),
            prazo: item.prazo ?? "",
          }
        : vazio,
    );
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
      disciplina,
      titulo,
      carga: campos.carga,
      horas_estimadas: horas,
      dificuldade: Number(campos.dificuldade),
      prazo: campos.prazo || null,
    };
    void executar(async () => {
      const salvo = await salvarMaterial(dados, id);
      atualizar(id === undefined ? [...itens, salvo] : itens.map((item) => (item.id === id ? salvo : item)));
      setEditor(null);
      setAviso(id === undefined ? "Material adicionado ao acervo." : "Material atualizado.");
      if (real) recarregar();
    });
  }

  function remover() {
    if (!exclusao) return;
    const id = exclusao.id;
    void executar(async () => {
      await excluirMaterial(id);
      atualizar(itens.filter((item) => item.id !== id));
      setExclusao(null);
      setAviso("Material removido do acervo.");
      if (real) recarregar();
    });
  }

  function removerDocumento() {
    if (!exclusaoDoc) return;
    const docId = exclusaoDoc.documento_id;
    const nome = exclusaoDoc.nome_arquivo;
    void executar(async () => {
      await excluirDocumento(docId);
      setDocumentos((atuais) => atuais.filter((doc) => doc.documento_id !== docId));
      setExclusaoDoc(null);
      setAviso(`Documento "${nome}" e seus trechos indexados foram removidos.`);
      if (real) recarregar();
    });
  }

  return (
    <div className="acervo">
      <section className="acervo__cartao" aria-labelledby="titulo-lista">
        <div className="acervo__cabecalho">
          <h2 id="titulo-lista">Seus materiais por disciplina</h2>
          <div className="acoes">
            <a className="botao" href="#enviar">Enviar documento</a>
            <button
              className="botao botao--principal"
              type="button"
              disabled={ocupado || carregando}
              onClick={() => abrir()}
            >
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
            <h3 ref={tituloEditor} tabIndex={-1}>
              {editor === "novo" ? "Cadastrar material" : "Editar material"}
            </h3>
            <div className="acervo__campos">
              <label className="campo__etiqueta">
                Disciplina
                <input
                  required
                  maxLength={120}
                  className="entrada"
                  value={campos.disciplina}
                  onChange={(e) => setCampos({ ...campos, disciplina: e.target.value })}
                />
              </label>
              <label className="campo__etiqueta">
                Título do material
                <input
                  required
                  maxLength={200}
                  className="entrada"
                  value={campos.titulo}
                  onChange={(e) => setCampos({ ...campos, titulo: e.target.value })}
                />
              </label>
              <label className="campo__etiqueta">
                Carga cognitiva
                <select
                  className="entrada"
                  value={campos.carga}
                  onChange={(e) => setCampos({ ...campos, carga: e.target.value as Material["carga"] })}
                >
                  <option value="baixa">Baixa</option>
                  <option value="alta">Alta</option>
                </select>
              </label>
              <label className="campo__etiqueta">
                Horas estimadas
                <input
                  type="number"
                  inputMode="decimal"
                  step="any"
                  max={200}
                  required
                  className="entrada"
                  value={campos.horas}
                  onChange={(e) => setCampos({ ...campos, horas: e.target.value })}
                />
              </label>
              <label className="campo__etiqueta">
                Dificuldade
                <select
                  className="entrada"
                  value={campos.dificuldade}
                  onChange={(e) => setCampos({ ...campos, dificuldade: e.target.value })}
                >
                  {[1, 2, 3, 4, 5].map((nota) => (
                    <option key={nota} value={nota}>
                      {nota}
                    </option>
                  ))}
                </select>
              </label>
              <label className="campo__etiqueta">
                Prazo (opcional)
                <input
                  type="date"
                  className="entrada"
                  value={campos.prazo}
                  onChange={(e) => setCampos({ ...campos, prazo: e.target.value })}
                />
              </label>
            </div>
            {prazoVencido(campos.prazo) && (
              <p className="texto-menor aviso" role="status">Esse prazo já passou. Confira a data antes de salvar.</p>
            )}
            <div className="acoes">
              <button
                className="botao"
                type="button"
                disabled={ocupado}
                onClick={() => {
                  setEditor(null);
                  setErro(undefined);
                }}
              >
                Cancelar
              </button>
              <button className="botao botao--principal" type="submit" disabled={ocupado}>
                {ocupado ? "Salvando…" : editor === "novo" ? "Adicionar material" : "Salvar alteração"}
              </button>
            </div>
          </form>
        )}

        {!carregando && erroLista === undefined && itens.length === 0 && (
          <p className="secundario">Seu acervo está vazio. Cadastre um material ou envie um documento.</p>
        )}

        {gruposPorDisciplina.length > 0 && (
          <div className="acervo__grupos">
            {gruposPorDisciplina.map((grupo) => (
              <section key={grupo.disciplina} className="acervo__grupo" aria-label={grupo.disciplina}>
                <header className="acervo__grupo-cab">
                  <h3>{grupo.disciplina}</h3>
                  <span className="texto-menor secundario">
                    {grupo.itens.length} {grupo.itens.length === 1 ? "material" : "materiais"} ·{" "}
                    {grupo.totalHoras.toLocaleString("pt-BR")} h estimadas
                  </span>
                </header>
                <ul className="acervo__lista">
                  {grupo.itens.map((item) => (
                    <li key={item.id} className="acervo__item">
                      <h4>{item.titulo}</h4>
                      <p className="texto-menor">
                        Carga {item.carga} · {item.horas_estimadas.toLocaleString("pt-BR")} h · dificuldade{" "}
                        {item.dificuldade}/5
                        {item.prazo && (
                          <>
                            {" "}
                            · prazo <time dateTime={item.prazo}>{prazoCurto(item.prazo)}</time>
                            {prazoVencido(item.prazo) && " (vencido)"}
                          </>
                        )}
                      </p>
                      {exclusao?.id === item.id ? (
                        <>
                          <p>Remover este material do acervo?</p>
                          <div className="acoes">
                            <button
                              className="botao"
                              type="button"
                              disabled={ocupado}
                              onClick={() => {
                                setExclusao(null);
                                setErro(undefined);
                              }}
                            >
                              Cancelar remoção
                            </button>
                            <button className="botao" type="button" disabled={ocupado} onClick={remover}>
                              {ocupado ? "Removendo…" : "Confirmar remoção"}
                            </button>
                          </div>
                        </>
                      ) : (
                        <div className="acoes">
                          <button
                            className="botao"
                            type="button"
                            disabled={ocupado || carregando}
                            onClick={() => abrir(item)}
                          >
                            Editar<span className="sr-only"> {item.titulo}</span>
                          </button>
                          <button
                            className="botao"
                            type="button"
                            disabled={ocupado || carregando}
                            onClick={() => {
                              setEditor(null);
                              setExclusaoDoc(null);
                              setErro(undefined);
                              setExclusao(item);
                            }}
                          >
                            Remover<span className="sr-only"> {item.titulo}</span>
                          </button>
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        )}

        {itens.length > 0 && contexto && checkin && !carregando && erroLista === undefined && (
          <Link className="botao botao--principal" href="/plano" onClick={() => definir({ materiais: itens })}>
            Continuar para o plano
          </Link>
        )}
      </section>

      <section className="acervo__cartao" aria-labelledby="titulo-documentos">
        <div className="acervo__cabecalho">
          <h2 id="titulo-documentos">Documentos enviados</h2>
          <span className="texto-menor secundario">Indexados para consulta no Assistente</span>
        </div>

        {erroDocs !== undefined && (
          <AvisoErro
            titulo="Não foi possível carregar os metadados dos documentos"
            erro={erroDocs}
            mensagem="Tente novamente em instantes."
            tentarNovamente={recarregar}
            desabilitarTentativa={carregando}
          />
        )}

        {!carregando && erroDocs === undefined && documentos.length === 0 && (
          <p className="secundario">Nenhum documento enviado ainda. Use o envio multimodal abaixo para extrair e indexar PDFs ou imagens.</p>
        )}

        {documentos.length > 0 && (
          <ul className="acervo__lista">
            {documentos.map((doc) => {
              const dataDoc = formatarDataDocumento(doc.criado_em);
              const vinculados = doc.materiais_vinculados
                .map((id) => mapaMateriaisPorId.get(id)?.titulo ?? id)
                .filter(Boolean);

              return (
                <li key={doc.documento_id} className="acervo__item">
                  <h4>{doc.nome_arquivo}</h4>
                  <p className="texto-menor secundario">
                    Tipo: {doc.tipo.toUpperCase()}
                    {dataDoc ? ` · Enviado em ${dataDoc}` : ""} · {doc.trechos_indexados} trecho(s) indexado(s)
                  </p>
                  {vinculados.length > 0 && (
                    <p className="texto-menor">
                      Materiais vinculados: {vinculados.join(", ")}
                    </p>
                  )}
                  {exclusaoDoc?.documento_id === doc.documento_id ? (
                    <>
                      <p>Remover este documento e seus trechos da busca?</p>
                      <div className="acoes">
                        <button
                          className="botao"
                          type="button"
                          disabled={ocupado}
                          onClick={() => {
                            setExclusaoDoc(null);
                            setErro(undefined);
                          }}
                        >
                          Cancelar
                        </button>
                        <button className="botao" type="button" disabled={ocupado} onClick={removerDocumento}>
                          {ocupado ? "Removendo…" : "Confirmar remoção"}
                        </button>
                      </div>
                    </>
                  ) : (
                    <div className="acoes">
                      <button
                        className="botao"
                        type="button"
                        disabled={ocupado || carregando}
                        onClick={() => {
                          setEditor(null);
                          setExclusao(null);
                          setErro(undefined);
                          setExclusaoDoc(doc);
                        }}
                      >
                        Remover documento<span className="sr-only"> {doc.nome_arquivo}</span>
                      </button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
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
