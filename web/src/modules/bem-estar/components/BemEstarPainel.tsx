"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { ehCancelamento } from "@/lib/api";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { deslocar, segundaDaSemana } from "@/modules/plano/semana";

import { obterResumoBemEstar, type DiaBemEstar, type DiaSemanaCurto, type ResumoBemEstar } from "../service";
import "./bem-estar.css";

const ROTULO_DIA: Record<DiaSemanaCurto, string> = {
  seg: "Seg",
  ter: "Ter",
  qua: "Qua",
  qui: "Qui",
  sex: "Sex",
  sab: "Sáb",
  dom: "Dom",
};

function hojeLocalIso(): string {
  const agora = new Date();
  return new Date(Date.UTC(agora.getFullYear(), agora.getMonth(), agora.getDate())).toISOString().slice(0, 10);
}

function dataCurta(iso: string): string {
  return new Intl.DateTimeFormat("pt-BR", { day: "2-digit", month: "2-digit", timeZone: "UTC" }).format(
    new Date(`${iso}T00:00:00Z`),
  );
}

function formatarNumero(valor: number | null, sufixo = ""): string {
  if (valor === null) return "—";
  return `${valor.toLocaleString("pt-BR", { maximumFractionDigits: 1 })}${sufixo}`;
}

function formatarDelta(delta: number | null, sufixo = ""): string {
  if (delta === null) return "Sem base na semana anterior";
  if (delta === 0) return "Igual à semana anterior";
  const sinal = delta > 0 ? "+" : "";
  return `${sinal}${delta.toLocaleString("pt-BR", { maximumFractionDigits: 1 })}${sufixo} vs semana anterior`;
}

function GraficoEnergiaEstresse({ dias }: { dias: DiaBemEstar[] }) {
  const largura = 420;
  const altura = 180;
  const padEsq = 28;
  const padDir = 16;
  const padTopo = 14;
  const padBase = 28;
  const areaW = largura - padEsq - padDir;
  const areaH = altura - padTopo - padBase;
  const xDe = (idx: number) => padEsq + (dias.length > 1 ? (idx / (dias.length - 1)) * areaW : areaW / 2);
  const yDe = (val: number) => padTopo + ((5 - val) / 4) * areaH;

  const segmentos = (campo: "energia" | "estresse") => {
    const caminhos: string[] = [];
    let atual: string[] = [];
    dias.forEach((dia, idx) => {
      const v = dia[campo];
      if (v === null) {
        if (atual.length >= 2) caminhos.push(atual.join(" "));
        atual = [];
      } else {
        atual.push(`${atual.length === 0 ? "M" : "L"}${xDe(idx).toFixed(1)},${yDe(v).toFixed(1)}`);
      }
    });
    if (atual.length >= 2) caminhos.push(atual.join(" "));
    return caminhos;
  };

  return (
    <svg
      className="bem-estar__svg"
      viewBox={`0 0 ${largura} ${altura}`}
      role="img"
      aria-label="Gráfico semanal de energia e estresse (escala de 1 a 5)"
    >
      {[1, 2, 3, 4, 5].map((nivel) => {
        const y = yDe(nivel);
        return (
          <g key={nivel}>
            <line x1={padEsq} y1={y} x2={largura - padDir} y2={y} stroke="var(--linha)" strokeWidth="1" />
            <text x={8} y={y + 4} fontSize="10" fill="var(--tinta-secundaria)">
              {nivel}
            </text>
          </g>
        );
      })}

      {segmentos("energia").map((d, i) => (
        <path key={`e-${i}`} d={d} fill="none" stroke="var(--grafico-energia)" strokeWidth="2.5" strokeLinecap="round" />
      ))}

      {segmentos("estresse").map((d, i) => (
        <path
          key={`s-${i}`}
          d={d}
          fill="none"
          stroke="var(--grafico-estresse)"
          strokeWidth="2.5"
          strokeDasharray="5 3"
          strokeLinecap="round"
        />
      ))}

      {dias.map((dia, idx) => {
        const x = xDe(idx);
        return (
          <g key={dia.dia}>
            {dia.energia !== null && (
              <circle cx={x} cy={yDe(dia.energia)} r="4" fill="var(--grafico-energia)">
                <title>{`${ROTULO_DIA[dia.dia_semana]}: Energia ${dia.energia}/5`}</title>
              </circle>
            )}
            {dia.estresse !== null && (
              <circle cx={x} cy={yDe(dia.estresse)} r="4" fill="var(--grafico-estresse)">
                <title>{`${ROTULO_DIA[dia.dia_semana]}: Estresse ${dia.estresse}/5`}</title>
              </circle>
            )}
            <text x={x} y={altura - 8} textAnchor="middle" fontSize="10" fill="var(--tinta-secundaria)">
              {ROTULO_DIA[dia.dia_semana]}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function GraficoSono({ dias, metaSono }: { dias: DiaBemEstar[]; metaSono: number }) {
  const largura = 420;
  const altura = 180;
  const padEsq = 32;
  const padDir = 16;
  const padTopo = 16;
  const padBase = 28;
  const areaW = largura - padEsq - padDir;
  const areaH = altura - padTopo - padBase;

  const maximoHoras = Math.max(
    10,
    Math.ceil(metaSono + 1),
    ...dias.map((d) => Math.ceil(d.horas_sono ?? 0)),
  );
  const passo = areaW / Math.max(1, dias.length);
  const larguraBarra = Math.min(34, passo * 0.56);
  const yDe = (h: number) => padTopo + (1 - Math.min(maximoHoras, h) / maximoHoras) * areaH;
  const yMeta = yDe(metaSono);

  return (
    <svg
      className="bem-estar__svg"
      viewBox={`0 0 ${largura} ${altura}`}
      role="img"
      aria-label={`Gráfico semanal de horas de sono com linha de meta em ${metaSono} horas`}
    >
      {[0, Math.round(maximoHoras / 2), maximoHoras].map((marca) => {
        const y = yDe(marca);
        return (
          <g key={marca}>
            <line x1={padEsq} y1={y} x2={largura - padDir} y2={y} stroke="var(--linha)" strokeWidth="1" />
            <text x={4} y={y + 4} fontSize="10" fill="var(--tinta-secundaria)">
              {marca}h
            </text>
          </g>
        );
      })}

      {dias.map((dia, idx) => {
        const centroX = padEsq + passo * idx + passo / 2;
        const x = centroX - larguraBarra / 2;
        const horas = dia.horas_sono;
        const y = horas !== null ? yDe(horas) : yDe(0);
        const hBarra = horas !== null ? Math.max(2, yDe(0) - y) : 0;
        const abaixoMeta = horas !== null && horas < metaSono;

        return (
          <g key={dia.dia}>
            {horas !== null && (
              <rect
                x={x}
                y={y}
                width={larguraBarra}
                height={hBarra}
                rx="4"
                fill={abaixoMeta ? "var(--atencao)" : "var(--grafico-sono)"}
              >
                <title>{`${ROTULO_DIA[dia.dia_semana]}: ${horas.toLocaleString("pt-BR")} h`}</title>
              </rect>
            )}
            <text x={centroX} y={altura - 8} textAnchor="middle" fontSize="10" fill="var(--tinta-secundaria)">
              {ROTULO_DIA[dia.dia_semana]}
            </text>
          </g>
        );
      })}

      <line
        x1={padEsq}
        y1={yMeta}
        x2={largura - padDir}
        y2={yMeta}
        stroke="var(--acento)"
        strokeWidth="2"
        strokeDasharray="6 4"
      />
      <text x={largura - padDir} y={Math.max(11, yMeta - 4)} textAnchor="end" fontSize="10" fill="var(--acento-escuro)">
        Meta {metaSono.toLocaleString("pt-BR")}h
      </text>
    </svg>
  );
}

export function BemEstarPainel() {
  const [semanaAtual] = useState(() => segundaDaSemana(hojeLocalIso()));
  const [semanaInicio, setSemanaInicio] = useState(semanaAtual);
  const [resumo, setResumo] = useState<ResumoBemEstar | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState<unknown>();
  const [tentativa, setTentativa] = useState(0);

  useEffect(() => {
    const controle = new AbortController();
    setCarregando(true);
    setErro(undefined);

    obterResumoBemEstar(semanaInicio, controle.signal)
      .then((dados) => {
        if (!controle.signal.aborted) {
          setResumo(dados);
          setErro(undefined);
        }
      })
      .catch((falha: unknown) => {
        if (!controle.signal.aborted && !ehCancelamento(falha)) setErro(falha);
      })
      .finally(() => {
        if (!controle.signal.aborted) setCarregando(false);
      });

    return () => controle.abort();
  }, [semanaInicio, tentativa]);

  return (
    <main className="bem-estar">
      <header className="bem-estar__topo">
        <div>
          <h1>Bem-estar na semana</h1>
          <p className="secundario">
            Acompanhe sono, energia, estresse e sessões concluídas com base nos seus check-ins reais.
          </p>
        </div>
        <Link className="botao botao--principal" href="/check-in">
          Fazer check-in
        </Link>
      </header>

      <div className="bem-estar__nav">
        <div className="acoes">
          <button
            type="button"
            className="botao"
            disabled={carregando}
            onClick={() => setSemanaInicio(deslocar(semanaInicio, -7))}
          >
            Semana anterior
          </button>
          <button
            type="button"
            className="botao"
            disabled={carregando || semanaInicio === semanaAtual}
            onClick={() => setSemanaInicio(semanaAtual)}
          >
            Semana atual
          </button>
          <button
            type="button"
            className="botao"
            disabled={carregando}
            onClick={() => setSemanaInicio(deslocar(semanaInicio, 7))}
          >
            Próxima semana
          </button>
        </div>
        <p role="status" className="texto-menor secundario">
          Semana de {dataCurta(semanaInicio)} a {dataCurta(deslocar(semanaInicio, 6))}
        </p>
      </div>

      {carregando && !resumo && <p role="status">Carregando resumo semanal de bem-estar…</p>}

      {erro !== undefined && (
        <AvisoErro
          titulo="Não foi possível carregar o resumo de bem-estar"
          erro={erro}
          mensagem="Tente novamente em instantes."
          tentarNovamente={() => setTentativa((n) => n + 1)}
          desabilitarTentativa={carregando}
        />
      )}

      {resumo && resumo.total_checkins === 0 && (
        <section className="bem-estar__vazio" aria-labelledby="bem-estar-vazio-titulo">
          <h2 id="bem-estar-vazio-titulo">Nenhum check-in registrado nesta semana</h2>
          <p className="secundario">{resumo.leitura.resumo}</p>
          {resumo.sessoes_concluidas > 0 && (
            <p className="texto-menor">
              Você já concluiu <strong>{resumo.sessoes_concluidas}</strong> de{" "}
              <strong>{resumo.sessoes_planejadas}</strong> sessão(ões) planejada(s) nesta semana.
            </p>
          )}
          <div className="acoes">
            <Link className="botao botao--principal" href="/check-in">
              Registrar check-in de hoje
            </Link>
            <Link className="botao" href="/hoje">
              Ir para Hoje
            </Link>
          </div>
        </section>
      )}

      {resumo && resumo.total_checkins > 0 && (
        <>
          <section className="bem-estar__kpis" aria-label="Indicadores da semana">
            <article className="bem-estar__kpi">
              <span className="bem-estar__kpi-rotulo">Sono médio</span>
              <strong className="bem-estar__kpi-valor">{formatarNumero(resumo.sono_medio_h, " h")}</strong>
              <span className="bem-estar__delta">
                {formatarDelta(resumo.delta_sono_medio_h, " h")} · Meta {resumo.meta_sono_h.toLocaleString("pt-BR")} h
              </span>
            </article>

            <article className="bem-estar__kpi">
              <span className="bem-estar__kpi-rotulo">Noites abaixo da meta</span>
              <strong className="bem-estar__kpi-valor">{resumo.noites_abaixo_meta}</strong>
              <span className="bem-estar__delta">{formatarDelta(resumo.delta_noites_abaixo_meta)}</span>
            </article>

            <article className="bem-estar__kpi">
              <span className="bem-estar__kpi-rotulo">Energia / Estresse</span>
              <strong className="bem-estar__kpi-valor">
                {formatarNumero(resumo.energia_media)} / {formatarNumero(resumo.estresse_medio)}
              </strong>
              <span className="bem-estar__delta">
                Energia: {formatarDelta(resumo.delta_energia_media)} · Estresse: {formatarDelta(resumo.delta_estresse_medio)}
              </span>
            </article>

            <article className="bem-estar__kpi">
              <span className="bem-estar__kpi-rotulo">Sessões concluídas</span>
              <strong className="bem-estar__kpi-valor">
                {resumo.sessoes_concluidas}/{resumo.sessoes_planejadas}
              </strong>
              <span className="bem-estar__delta">
                {formatarDelta(resumo.delta_sessoes_concluidas)} · {resumo.total_checkins} check-in(s)
              </span>
            </article>
          </section>

          <div className="bem-estar__graficos">
            <section className="bem-estar__cartao" aria-labelledby="titulo-grafico-energia">
              <h2 id="titulo-grafico-energia">Energia e Estresse na semana</h2>
              <div className="bem-estar__legenda">
                <span className="bem-estar__legenda-item">
                  <span className="bem-estar__cor bem-estar__cor--energia" aria-hidden="true" /> Energia (1–5)
                </span>
                <span className="bem-estar__legenda-item">
                  <span className="bem-estar__cor bem-estar__cor--estresse" aria-hidden="true" /> Estresse (1–5)
                </span>
              </div>
              <GraficoEnergiaEstresse dias={resumo.dias} />
              <div className="bem-estar__tabela-wrap">
                <table className="bem-estar__tabela">
                  <thead>
                    <tr>
                      <th>Dia</th>
                      <th>Energia</th>
                      <th>Estresse</th>
                      <th>Sessões</th>
                    </tr>
                  </thead>
                  <tbody>
                    {resumo.dias.map((dia) => (
                      <tr key={dia.dia}>
                        <td>
                          {ROTULO_DIA[dia.dia_semana]} ({dataCurta(dia.dia)})
                        </td>
                        <td>{dia.energia !== null ? `${dia.energia}/5` : "Sem check-in"}</td>
                        <td>{dia.estresse !== null ? `${dia.estresse}/5` : "Sem check-in"}</td>
                        <td>{dia.sessoes_concluidas}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="bem-estar__cartao" aria-labelledby="titulo-grafico-sono">
              <h2 id="titulo-grafico-sono">Sono na semana</h2>
              <div className="bem-estar__legenda">
                <span className="bem-estar__legenda-item">
                  <span className="bem-estar__cor bem-estar__cor--sono" aria-hidden="true" /> Horas dormidas
                </span>
                <span>Linha tracejada: meta de {resumo.meta_sono_h.toLocaleString("pt-BR")} h</span>
              </div>
              <GraficoSono dias={resumo.dias} metaSono={resumo.meta_sono_h} />
              <div className="bem-estar__tabela-wrap">
                <table className="bem-estar__tabela">
                  <thead>
                    <tr>
                      <th>Dia</th>
                      <th>Horas de sono</th>
                      <th>Situação</th>
                    </tr>
                  </thead>
                  <tbody>
                    {resumo.dias.map((dia) => (
                      <tr key={dia.dia}>
                        <td>
                          {ROTULO_DIA[dia.dia_semana]} ({dataCurta(dia.dia)})
                        </td>
                        <td>{dia.horas_sono !== null ? `${dia.horas_sono.toLocaleString("pt-BR")} h` : "Sem check-in"}</td>
                        <td>
                          {dia.horas_sono === null
                            ? "—"
                            : dia.horas_sono < resumo.meta_sono_h
                              ? "Abaixo da meta"
                              : "Dentro da meta"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>

          <section className="bem-estar__cartao" aria-labelledby="titulo-como-foi">
            <h2 id="titulo-como-foi">Como foi a semana</h2>
            <p>{resumo.leitura.resumo}</p>
            <div className="bem-estar__leitura-grade">
              <article className="bem-estar__bloco">
                <h3>O que funcionou</h3>
                {resumo.leitura.funcionou.length > 0 ? (
                  <ul>
                    {resumo.leitura.funcionou.map((item, i) => (
                      <li key={i}>{item}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="texto-menor secundario">Registre mais dias para destacar seus pontos fortes.</p>
                )}
              </article>

              <article className="bem-estar__bloco">
                <h3>O que pesou</h3>
                {resumo.leitura.pesou.length > 0 ? (
                  <ul>
                    {resumo.leitura.pesou.map((item, i) => (
                      <li key={i}>{item}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="texto-menor secundario">Nenhum sinal de sobrecarga identificado nos check-ins desta semana.</p>
                )}
              </article>

              <article className="bem-estar__bloco">
                <h3>O que ajustar</h3>
                {resumo.leitura.ajustar.length > 0 ? (
                  <ul>
                    {resumo.leitura.ajustar.map((item, i) => (
                      <li key={i}>{item}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="texto-menor secundario">Mantenha a consistência dos horários e pausas na próxima semana.</p>
                )}
              </article>
            </div>
          </section>
        </>
      )}
    </main>
  );
}
