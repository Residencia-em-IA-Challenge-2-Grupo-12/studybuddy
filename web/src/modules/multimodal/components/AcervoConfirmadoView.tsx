"use client";

import type { AcervoConfirmado } from "../types";

interface AcervoConfirmadoViewProps {
  acervo: AcervoConfirmado;
  onNovoUpload: () => void;
  onRemoverMaterial: (id: string) => void;
  onRemoverJanela: (idx: number) => void;
  onLimparAcervo: () => void;
}

function formatarHora(h: string): string {
  return h.length >= 5 ? h.slice(0, 5) : h;
}

export function AcervoConfirmadoView({
  acervo,
  onNovoUpload,
  onRemoverMaterial,
  onRemoverJanela,
  onLimparAcervo,
}: AcervoConfirmadoViewProps) {
  return (
    <section className="sb-stack" aria-label="Materiais confirmados no acervo">
      <div className="sb-card sb-stack">
        <div className="sb-item-head">
          <div>
            <h2 className="sb-item-title">Acervo confirmado ({acervo.materiais.length} materiais)</h2>
            <p className="sb-subtitle">
              Somente os itens revisados e aceitos por você ficam neste acervo. Ele é guardado à parte e ainda não alimenta a grade semanal; para montar o plano, cadastre os materiais no fluxo principal.
            </p>
          </div>
          <div className="sb-actions-left">
            <button type="button" className="sb-btn sb-btn-primary sb-btn-sm" onClick={onNovoUpload}>
              Enviar novo documento
            </button>
            {(acervo.materiais.length > 0 || acervo.janelas.length > 0) && (
              <button type="button" className="sb-btn sb-btn-danger sb-btn-sm" onClick={onLimparAcervo}>
                Limpar acervo
              </button>
            )}
          </div>
        </div>

        {acervo.materiais.length === 0 ? (
          <div className="sb-alert sb-alert-info">
            Nenhum material confirmado no acervo ainda. Envie um PDF ou foto e aceite os itens revisados.
          </div>
        ) : (
          <div className="sb-stack" style={{ gap: 10 }}>
            {acervo.materiais.map((m) => (
              <article key={m.id} className="sb-item-card" data-status="aceito">
                <div className="sb-item-head">
                  <div>
                    <h3 className="sb-item-title">
                      {m.disciplina} — {m.titulo}
                    </h3>
                    <p className="sb-subtitle">
                      Carga: {m.carga === "alta" ? "Alta" : "Baixa"} · {m.horas_estimadas}h · Dificuldade{" "}
                      {m.dificuldade}/5 · Prazo: {m.prazo ?? "sem prazo fixo"}
                    </p>
                  </div>
                  <button
                    type="button"
                    className="sb-btn sb-btn-sm sb-btn-danger"
                    onClick={() => onRemoverMaterial(m.id)}
                  >
                    Remover
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </div>

      {acervo.janelas.length > 0 && (
        <div className="sb-card sb-stack">
          <h3 className="sb-item-title">Horários confirmados ({acervo.janelas.length})</h3>
          {acervo.janelas.map((j, idx) => (
            <article key={`${j.janela.dia}-${j.janela.inicio}-${idx}`} className="sb-item-card" data-status="aceito">
              <div className="sb-item-head">
                <div className="sb-field-value">
                  <strong>{j.tipo === "ocupado" ? "Ocupado (aula)" : "Prazo"}</strong>
                  {j.janela.dia} · {formatarHora(j.janela.inicio)}–{formatarHora(j.janela.fim)}
                </div>
                <button
                  type="button"
                  className="sb-btn sb-btn-sm sb-btn-danger"
                  onClick={() => onRemoverJanela(idx)}
                >
                  Remover
                </button>
              </div>
              <div className="sb-evidence">
                <span className="sb-evidence-loc">{j.descricao}</span>
                <span>&ldquo;{j.evidencia.trecho}&rdquo;</span>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
