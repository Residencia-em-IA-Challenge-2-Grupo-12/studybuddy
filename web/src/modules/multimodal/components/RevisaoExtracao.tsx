"use client";

import { useState } from "react";
import { confirmarExtracao } from "@/modules/jornada/extracoes";

import { confirmarParaMaterial } from "../service";
import type {
  CampoMaterial,
  CargaCognitiva,
  Evidencia,
  ItemRevisaoJanela,
  ItemRevisaoMaterial,
  Janela,
  JanelaExtraida,
  Material,
  MaterialExtraido,
  ResultadoExtracao,
  TipoJanelaExtraida,
} from "../types";
import { LIMITES_ARQUIVO } from "../validacao";

interface RevisaoExtracaoProps {
  resultado: ResultadoExtracao;
  onVoltarUpload: () => void;
  onConfirmarParaAcervo: (materiais: Material[], janelas: JanelaExtraida[]) => void;
}

function formatarLocalizacao(ev?: Evidencia): string {
  if (!ev) return "Sem evidência direta";
  if (ev.pagina !== null && ev.regiao) return `Pág. ${ev.pagina} · ${ev.regiao}`;
  if (ev.pagina !== null) return `Pág. ${ev.pagina}`;
  if (ev.regiao) return ev.regiao;
  return "Documento";
}

function formatarHora(h: string): string {
  return h.length >= 5 ? h.slice(0, 5) : h;
}

function precisaAtencao(item: MaterialExtraido): boolean {
  return item.requer_confirmacao || item.confianca < LIMITES_ARQUIVO.limiarConfiancaBaixa;
}

function EvidenciaBloco({ evidencia }: { evidencia?: Evidencia }) {
  if (!evidencia) {
    return (
      <div className="sb-evidence">
        <span className="sb-evidence-loc">Estimado/sem trecho literal</span>
        <span>Confira este valor antes de aceitar.</span>
      </div>
    );
  }
  return (
    <div className="sb-evidence">
      <span className="sb-evidence-loc">{formatarLocalizacao(evidencia)}</span>
      <span>&ldquo;{evidencia.trecho}&rdquo;</span>
    </div>
  );
}

export function RevisaoExtracao({
  resultado,
  onVoltarUpload,
  onConfirmarParaAcervo,
}: RevisaoExtracaoProps) {
  const [materiais, setMateriais] = useState<ItemRevisaoMaterial[]>(() =>
    resultado.materiais.map((m) => ({
      status: "pendente",
      editado: false,
      dados: { ...m },
    }))
  );
  const [janelas, setJanelas] = useState<ItemRevisaoJanela[]>(() =>
    resultado.janelas.map((j) => ({
      status: "pendente",
      editado: false,
      dados: { ...j, janela: { ...j.janela } },
    }))
  );
  const [confirmando, setConfirmando] = useState(false);
  const [erroConfirmacao, setErroConfirmacao] = useState<string | null>(null);
  const [editandoIdx, setEditandoIdx] = useState<number | null>(null);
  const [editandoJanelaIdx, setEditandoJanelaIdx] = useState<number | null>(null);

  const aceitosMat = materiais.filter((m) => m.status === "aceito");
  const aceitasJan = janelas.filter((j) => j.status === "aceito");
  const descartados =
    materiais.filter((m) => m.status === "descartado").length +
    janelas.filter((j) => j.status === "descartado").length;

  const totalAceitos = aceitosMat.length + aceitasJan.length;
  const semItens = materiais.length === 0 && janelas.length === 0;

  function atualizarStatusMaterial(idx: number, status: ItemRevisaoMaterial["status"]) {
    setMateriais((prev) => prev.map((it, i) => (i === idx ? { ...it, status } : it)));
    if (editandoIdx === idx && status !== "aceito") setEditandoIdx(null);
  }

  function atualizarCampoMaterial<K extends CampoMaterial>(
    idx: number,
    campo: K,
    valor: MaterialExtraido[K]
  ) {
    setMateriais((prev) =>
      prev.map((it, i) =>
        i === idx
          ? {
              ...it,
              editado: true,
              dados: { ...it.dados, [campo]: valor },
            }
          : it
      )
    );
  }

  function atualizarStatusJanela(idx: number, status: ItemRevisaoJanela["status"]) {
    setJanelas((prev) => prev.map((it, i) => (i === idx ? { ...it, status } : it)));
    if (editandoJanelaIdx === idx && status !== "aceito") setEditandoJanelaIdx(null);
  }

  function atualizarJanelaDados(
    idx: number,
    patch: Partial<Pick<JanelaExtraida, "descricao" | "tipo">> & { janela?: Partial<Janela> }
  ) {
    setJanelas((prev) =>
      prev.map((it, i) =>
        i === idx
          ? {
              ...it,
              editado: true,
              dados: {
                ...it.dados,
                ...(patch.descricao !== undefined ? { descricao: patch.descricao } : {}),
                ...(patch.tipo !== undefined ? { tipo: patch.tipo } : {}),
                janela: patch.janela ? { ...it.dados.janela, ...patch.janela } : it.dados.janela,
              },
            }
          : it
      )
    );
  }

  /** Aceita em lote só o que não exige conferência individual; itens com requer_confirmacao ou
   *  confiança baixa continuam pendentes até o usuário aceitar (ou editar) um a um. */
  function aceitarTodos() {
    setMateriais((prev) =>
      prev.map((it) => (it.status !== "pendente" || precisaAtencao(it.dados) ? it : { ...it, status: "aceito" }))
    );
    setJanelas((prev) => 
      prev.map((it) =>
        it.status === "pendente" && it.dados.confianca >= LIMITES_ARQUIVO.limiarConfiancaBaixa
          ? { ...it, status: "aceito" }
          : it
      )
    );
  }

  async function confirmarEnvio() {
    if (confirmando) return;
    setConfirmando(true);
    setErroConfirmacao(null);
    try {
      const confirmados = await confirmarExtracao(
        resultado,
        aceitosMat.map((m) => confirmarParaMaterial(m.dados)),
        janelas.flatMap((j, indice) => j.status === "aceito" ? [{ indice, dados: j.dados }] : []),
      );
      onConfirmarParaAcervo(confirmados.materiais, confirmados.janelas);
    } catch (exc) {
      setErroConfirmacao(exc instanceof Error ? exc.message : "Não foi possível confirmar a extração.");
    } finally {
      setConfirmando(false);
    }
  }

  return (
    <section className="sb-stack" aria-label="Revisão e confirmação da extração">
      {erroConfirmacao && <p role="alert">{erroConfirmacao}</p>}
      <div className="sb-card sb-stack">
        <div className="sb-item-head">
          <div>
            <h2 className="sb-item-title">Documento analisado: {resultado.documento.nome_arquivo}</h2>
            <p className="sb-subtitle">
              Tipo: {resultado.documento.tipo.toUpperCase()}
              {resultado.documento.paginas ? ` · ${resultado.documento.paginas} página(s)` : ""} · Revise
              cada evidência antes de confirmar.
            </p>
          </div>
          <div className="sb-actions-left">
            <button type="button" className="sb-btn sb-btn-sm" onClick={onVoltarUpload}>
              Trocar arquivo
            </button>
            {!semItens && (
              <button type="button" className="sb-btn sb-btn-sm sb-btn-success" onClick={aceitarTodos}>
                Aceitar pendentes sem alerta
              </button>
            )}
          </div>
        </div>

        {resultado.avisos.length > 0 && (
          <div className="sb-alert sb-alert-warn" role="status">
            <strong>Avisos da extração:</strong>
            <ul className="sb-limits">
              {resultado.avisos.map((aviso, i) => (
                <li key={i}>{aviso}</li>
              ))}
            </ul>
          </div>
        )}

        {semItens && (
          <div className="sb-alert sb-alert-danger">
            <strong>Nenhum material ou horário confiável foi extraído.</strong> Nenhum dado foi inventado;
            envie outro arquivo ou uma foto mais nítida.
            <div style={{ marginTop: 12 }}>
              <button type="button" className="sb-btn sb-btn-primary" onClick={onVoltarUpload}>
                Enviar outro arquivo
              </button>
            </div>
          </div>
        )}
      </div>

      {materiais.length > 0 && (
        <div className="sb-card sb-stack">
          <h3 className="sb-item-title">Materiais extraídos ({materiais.length})</h3>
          {materiais.map((item, idx) => {
            const m = item.dados;
            const atencao = precisaAtencao(m);
            const emEdicao = editandoIdx === idx;
            const confiancaPct = Math.round(m.confianca * 100);

            return (
              <article
                key={m.id}
                className="sb-item-card"
                data-attention={atencao}
                data-status={item.status}
              >
                <div className="sb-item-head">
                  <h4 className="sb-item-title">
                    {m.disciplina} — {m.titulo}
                  </h4>
                  <div className="sb-badges-row">
                    {atencao && (
                      <span className="sb-badge sb-badge-warn">
                        {m.requer_confirmacao ? "Requer confirmação" : "Confiança baixa"} ({confiancaPct}%)
                      </span>
                    )}
                    {!atencao && (
                      <span className="sb-badge sb-badge-neutral">Confiança {confiancaPct}%</span>
                    )}
                    {item.editado && <span className="sb-badge sb-badge-neutral">Editado</span>}
                    {item.status === "aceito" && <span className="sb-badge sb-badge-success">Aceito</span>}
                    {item.status === "descartado" && (
                      <span className="sb-badge sb-badge-danger">Descartado</span>
                    )}
                  </div>
                </div>

                {emEdicao ? (
                  <div className="sb-stack">
                    <div className="sb-edit-grid">
                      <div>
                        <label className="sb-label" htmlFor={`disc-${idx}`}>
                          Disciplina
                        </label>
                        <input
                          id={`disc-${idx}`}
                          className="sb-input"
                          value={m.disciplina}
                          onChange={(e) => atualizarCampoMaterial(idx, "disciplina", e.target.value)}
                        />
                      </div>
                      <div>
                        <label className="sb-label" htmlFor={`tit-${idx}`}>
                          Título / Tópico
                        </label>
                        <input
                          id={`tit-${idx}`}
                          className="sb-input"
                          value={m.titulo}
                          onChange={(e) => atualizarCampoMaterial(idx, "titulo", e.target.value)}
                        />
                      </div>
                      <div>
                        <label className="sb-label" htmlFor={`carga-${idx}`}>
                          Carga cognitiva
                        </label>
                        <select
                          id={`carga-${idx}`}
                          className="sb-select"
                          value={m.carga}
                          onChange={(e) =>
                            atualizarCampoMaterial(idx, "carga", e.target.value as CargaCognitiva)
                          }
                        >
                          <option value="alta">Alta (exatas, programação, provas)</option>
                          <option value="baixa">Baixa (leitura leve, revisão)</option>
                        </select>
                      </div>
                      <div>
                        <label className="sb-label" htmlFor={`horas-${idx}`}>
                          Horas estimadas
                        </label>
                        <input
                          id={`horas-${idx}`}
                          type="number"
                          min={0.5}
                          step={0.5}
                          className="sb-input"
                          value={Number.isNaN(m.horas_estimadas) ? "" : m.horas_estimadas}
                          onChange={(e) =>
                            atualizarCampoMaterial(
                              idx,
                              "horas_estimadas",
                              e.target.value === "" ? Number.NaN : Number(e.target.value)
                            )
                          }
                          onBlur={(e) =>
                            atualizarCampoMaterial(
                              idx,
                              "horas_estimadas",
                              Math.max(0.5, Number(e.target.value) || 0.5)
                            )
                          }
                        />
                      </div>
                      <div>
                        <label className="sb-label" htmlFor={`dif-${idx}`}>
                          Dificuldade (1 a 5)
                        </label>
                        <input
                          id={`dif-${idx}`}
                          type="number"
                          min={1}
                          max={5}
                          className="sb-input"
                          value={Number.isNaN(m.dificuldade) ? "" : m.dificuldade}
                          onChange={(e) =>
                            atualizarCampoMaterial(
                              idx,
                              "dificuldade",
                              e.target.value === "" ? Number.NaN : Number(e.target.value)
                            )
                          }
                          onBlur={(e) =>
                            atualizarCampoMaterial(
                              idx,
                              "dificuldade",
                              Math.min(5, Math.max(1, Number(e.target.value) || 1))
                            )
                          }
                        />
                      </div>
                      <div>
                        <label className="sb-label" htmlFor={`prazo-${idx}`}>
                          Prazo (opcional)
                        </label>
                        <input
                          id={`prazo-${idx}`}
                          type="date"
                          className="sb-input"
                          value={m.prazo ?? ""}
                          onChange={(e) =>
                            atualizarCampoMaterial(idx, "prazo", e.target.value ? e.target.value : null)
                          }
                        />
                      </div>
                    </div>
                    <div className="sb-actions-left">
                      <button
                        type="button"
                        className="sb-btn sb-btn-sm sb-btn-primary"
                        onClick={() => {
                          atualizarStatusMaterial(idx, "aceito");
                          setEditandoIdx(null);
                        }}
                      >
                        Salvar e aceitar
                      </button>
                      <button
                        type="button"
                        className="sb-btn sb-btn-sm"
                        onClick={() => setEditandoIdx(null)}
                      >
                        Concluir edição
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="sb-stack" style={{ gap: 8 }}>
                    <div className="sb-field-row">
                      <div className="sb-field-value">
                        <strong>Disciplina</strong>
                        {m.disciplina}
                      </div>
                      <EvidenciaBloco evidencia={m.evidencias.disciplina} />
                    </div>
                    <div className="sb-field-row">
                      <div className="sb-field-value">
                        <strong>Título / Tópico</strong>
                        {m.titulo}
                      </div>
                      <EvidenciaBloco evidencia={m.evidencias.titulo ?? m.evidencias.disciplina} />
                    </div>
                    <div className="sb-field-row">
                      <div className="sb-field-value">
                        <strong>Carga · Horas · Dificuldade</strong>
                        {m.carga === "alta" ? "Alta" : "Baixa"} · {m.horas_estimadas}h · {m.dificuldade}/5
                      </div>
                      <EvidenciaBloco
                        evidencia={m.evidencias.horas_estimadas ?? m.evidencias.carga ?? m.evidencias.dificuldade}
                      />
                    </div>
                    <div className="sb-field-row">
                      <div className="sb-field-value">
                        <strong>Prazo</strong>
                        {m.prazo ?? "Sem prazo definido"}
                      </div>
                      <EvidenciaBloco evidencia={m.evidencias.prazo} />
                    </div>
                  </div>
                )}

                {!emEdicao && (
                  <div className="sb-actions-left">
                    <button
                      type="button"
                      className="sb-btn sb-btn-sm sb-btn-success"
                      onClick={() => atualizarStatusMaterial(idx, "aceito")}
                    >
                      {item.status === "aceito" ? "Aceito" : "Aceitar"}
                    </button>
                    <button
                      type="button"
                      className="sb-btn sb-btn-sm"
                      onClick={() => setEditandoIdx(idx)}
                    >
                      Editar
                    </button>
                    {item.status === "descartado" ? (
                      <button
                        type="button"
                        className="sb-btn sb-btn-sm"
                        onClick={() => atualizarStatusMaterial(idx, "pendente")}
                      >
                        Restaurar
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="sb-btn sb-btn-sm sb-btn-danger"
                        onClick={() => atualizarStatusMaterial(idx, "descartado")}
                      >
                        Descartar
                      </button>
                    )}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}

      {janelas.length > 0 && (
        <div className="sb-card sb-stack">
          <h3 className="sb-item-title">Horários e prazos na agenda ({janelas.length})</h3>
          {janelas.map((item, idx) => {
            const j = item.dados;
            const baixaConf = j.confianca < LIMITES_ARQUIVO.limiarConfiancaBaixa;
            const confiancaPct = Math.round(j.confianca * 100);
            const emEdicaoJan = editandoJanelaIdx === idx;
            return (
              <article
                key={`${j.janela.dia}-${j.janela.inicio}-${idx}`}
                className="sb-item-card"
                data-attention={baixaConf}
                data-status={item.status}
              >
                <div className="sb-item-head">
                  <h4 className="sb-item-title">
                    {j.descricao || (j.tipo === "ocupado" ? "Horário ocupado" : "Prazo")}
                  </h4>
                  <div className="sb-badges-row">
                    <span className="sb-badge sb-badge-neutral">
                      {j.tipo === "ocupado" ? "Ocupado (aula)" : "Prazo"}
                    </span>
                    <span className={`sb-badge ${baixaConf ? "sb-badge-warn" : "sb-badge-neutral"}`}>
                      {baixaConf ? "Confiança baixa" : "Confiança"} ({confiancaPct}%)
                    </span>
                    {item.editado && <span className="sb-badge sb-badge-neutral">Editado</span>}
                    {item.status === "aceito" && <span className="sb-badge sb-badge-success">Aceito</span>}
                    {item.status === "descartado" && (
                      <span className="sb-badge sb-badge-danger">Descartado</span>
                    )}
                  </div>
                </div>

                {emEdicaoJan ? (
                  <div className="sb-stack">
                    <div className="sb-edit-grid">
                      <div>
                        <label className="sb-label" htmlFor={`j-desc-${idx}`}>
                          Descrição
                        </label>
                        <input
                          id={`j-desc-${idx}`}
                          className="sb-input"
                          value={j.descricao}
                          onChange={(e) => atualizarJanelaDados(idx, { descricao: e.target.value })}
                        />
                      </div>
                      <div>
                        <label className="sb-label" htmlFor={`j-tipo-${idx}`}>
                          Tipo
                        </label>
                        <select
                          id={`j-tipo-${idx}`}
                          className="sb-select"
                          value={j.tipo}
                          onChange={(e) =>
                            atualizarJanelaDados(idx, { tipo: e.target.value as TipoJanelaExtraida })
                          }
                        >
                          <option value="ocupado">Ocupado (aula/compromisso)</option>
                          <option value="prazo">Prazo / prova</option>
                        </select>
                      </div>
                      <div>
                        <label className="sb-label" htmlFor={`j-dia-${idx}`}>
                          Data
                        </label>
                        <input
                          id={`j-dia-${idx}`}
                          type="date"
                          className="sb-input"
                          value={j.janela.dia}
                          onChange={(e) => atualizarJanelaDados(idx, { janela: { dia: e.target.value } })}
                        />
                      </div>
                      <div>
                        <label className="sb-label" htmlFor={`j-ini-${idx}`}>
                          Início
                        </label>
                        <input
                          id={`j-ini-${idx}`}
                          type="time"
                          className="sb-input"
                          value={formatarHora(j.janela.inicio)}
                          onChange={(e) => atualizarJanelaDados(idx, { janela: { inicio: e.target.value } })}
                        />
                      </div>
                      <div>
                        <label className="sb-label" htmlFor={`j-fim-${idx}`}>
                          Fim
                        </label>
                        <input
                          id={`j-fim-${idx}`}
                          type="time"
                          className="sb-input"
                          value={formatarHora(j.janela.fim)}
                          onChange={(e) => atualizarJanelaDados(idx, { janela: { fim: e.target.value } })}
                        />
                      </div>
                    </div>
                    <div className="sb-actions-left">
                      <button
                        type="button"
                        className="sb-btn sb-btn-sm sb-btn-primary"
                        onClick={() => {
                          atualizarStatusJanela(idx, "aceito");
                          setEditandoJanelaIdx(null);
                        }}
                      >
                        Salvar e aceitar
                      </button>
                      <button
                        type="button"
                        className="sb-btn sb-btn-sm"
                        onClick={() => setEditandoJanelaIdx(null)}
                      >
                        Concluir edição
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="sb-field-row">
                    <div className="sb-field-value">
                      <strong>Data e horário</strong>
                      {j.janela.dia} · {formatarHora(j.janela.inicio)}–{formatarHora(j.janela.fim)}
                    </div>
                    <EvidenciaBloco evidencia={j.evidencia} />
                  </div>
                )}

                {!emEdicaoJan && (
                  <div className="sb-actions-left">
                    <button
                      type="button"
                      className="sb-btn sb-btn-sm sb-btn-success"
                      onClick={() => atualizarStatusJanela(idx, "aceito")}
                    >
                      {item.status === "aceito" ? "Aceito" : "Aceitar"}
                    </button>
                    <button
                      type="button"
                      className="sb-btn sb-btn-sm"
                      onClick={() => setEditandoJanelaIdx(idx)}
                    >
                      Editar
                    </button>
                    {item.status === "descartado" ? (
                      <button
                        type="button"
                        className="sb-btn sb-btn-sm"
                        onClick={() => atualizarStatusJanela(idx, "pendente")}
                      >
                        Restaurar
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="sb-btn sb-btn-sm sb-btn-danger"
                        onClick={() => atualizarStatusJanela(idx, "descartado")}
                      >
                        Descartar
                      </button>
                    )}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}

      {!semItens && (
        <div className="sb-footer-bar">
          <div>
            <strong>
              {aceitosMat.length} material(is) e {aceitasJan.length} horário(s) aceitos
            </strong>
            <div className="sb-subtitle">
              {descartados} descartado(s) · Somente os itens aceitos entram no acervo.
            </div>
          </div>
          <button
            type="button"
            className="sb-btn sb-btn-primary"
            disabled={totalAceitos === 0 || confirmando}
            onClick={confirmarEnvio}
          >
            Enviar {totalAceitos} aceito(s) para o acervo
          </button>
        </div>
      )}
    </section>
  );
}
