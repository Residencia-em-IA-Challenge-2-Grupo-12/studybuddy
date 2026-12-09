"use client";

import { useEffect, useState } from "react";

import type { BlocoPlano, JanelaHTTP, PrazoCalendario } from "@/lib/contrato-jornada";
import { diasDesde, formatarDia, rotuloDia, segundaDaSemana, somarDias } from "@/modules/jornada/datas";

type Vista = "Dia" | "Semana" | "Mês" | "Agenda";
const VISTAS: Vista[] = ["Dia", "Semana", "Mês", "Agenda"];
const INICIO = 7 * 60;
const FIM = 22 * 60;

type Evento = JanelaHTTP & { id: string; titulo: string; categoria: string; bloco?: BlocoPlano };

export function eventosDaAgenda(
  blocos: BlocoPlano[], ocupados: JanelaHTTP[], compromissos: JanelaHTTP[],
): Evento[] {
  const janelaId = ({ dia, inicio, fim }: JanelaHTTP) => `${dia}/${minutos(inicio)}/${minutos(fim)}`;
  const fixos = new Set(compromissos.map(janelaId));
  const horarios = new Map([...ocupados, ...compromissos].map((janela) => [janelaId(janela), janela]));
  const materias = [...new Set(blocos.map(({ disciplina }) => disciplina))].sort();
  const cores = ["indigo", "mostarda", "verde", "terracota", "ameixa", "salmao", "rosa"];

  return [
    ...blocos.map((bloco) => ({
      ...bloco, bloco, id: bloco.bloco_ocorrencia_id, titulo: bloco.disciplina,
      categoria: cores[materias.indexOf(bloco.disciplina) % cores.length],
    })),
    ...Array.from(horarios, ([id, janela]) => ({
      ...janela, id, titulo: fixos.has(id) ? "Compromisso fixo" : "Horário ocupado", categoria: "ocupado",
    })),
  ].sort((a, b) => a.dia.localeCompare(b.dia) || a.inicio.localeCompare(b.inicio));
}

function minutos(hora: string) {
  const [h, m, s = 0] = hora.split(":").map(Number);
  return h * 60 + m + s / 60;
}

function faixa(evento: Evento) {
  return `${evento.inicio.slice(0, 5)}–${evento.fim.slice(0, 5)}`;
}

function rotuloEvento(evento: Evento) {
  return `${evento.titulo} · ${faixa(evento)}`;
}

export function intervaloDaVista(data: string, vista: Vista) {
  if (vista === "Dia") return { de: data, ate: data };
  if (vista !== "Mês") {
    const de = segundaDaSemana(data);
    return { de, ate: somarDias(de, 6) };
  }
  const de = segundaDaSemana(`${data.slice(0, 7)}-01`);
  return { de, ate: somarDias(de, 41) };
}

function proximoMes(dia: string, delta: number) {
  const data = new Date(`${dia.slice(0, 7)}-01T00:00:00Z`);
  data.setUTCMonth(data.getUTCMonth() + delta);
  return data.toISOString().slice(0, 10);
}

function AgendaLista({ dias, eventos, prazos, selecionar }: {
  dias: string[]; eventos: Evento[]; prazos: PrazoCalendario[]; selecionar?: (bloco: BlocoPlano) => void;
}) {
  const diasComItens = dias.filter((dia) => eventos.some((e) => e.dia === dia) || prazos.some((p) => p.data === dia));
  if (diasComItens.length === 0) return <p className="secundario">Nenhum evento neste período.</p>;

  return (
    <div className="agenda-lista">
      {diasComItens.map((dia) => (
        <section key={dia}>
          <h3><time dateTime={dia}>{rotuloDia(dia)}</time></h3>
          <ul>
            {eventos.filter((e) => e.dia === dia).map((evento) => {
              const { bloco } = evento;
              return (
                <li key={evento.id} data-categoria={evento.categoria}>
                  <span className="agenda-lista__hora">{faixa(evento)}</span>
                  {bloco && selecionar ? (
                    <button type="button" className="botao-texto" onClick={() => selecionar(bloco)}>
                      {evento.titulo}
                    </button>
                  ) : <strong>{evento.titulo}</strong>}
                  {bloco && <span className="texto-menor secundario">{bloco.tecnica}</span>}
                </li>
              );
            })}
            {prazos.filter((p) => p.data === dia).map((prazo, i) => (
              <li key={i}><span className="agenda-lista__hora">Prazo</span><strong>{prazo.titulo}</strong></li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function GradeHoraria({ dias, eventos, selecionar }: {
  dias: string[]; eventos: Evento[]; selecionar?: (bloco: BlocoPlano) => void;
}) {
  const horas = Array.from({ length: 16 }, (_, i) => `${String(i + 7).padStart(2, "0")}:00`);
  return (
    <div className="agenda-rolagem" tabIndex={0} role="region" aria-label="Grade horária de 07:00 a 22:00">
      <div className="agenda-grade" style={{ gridTemplateColumns: `3.5rem repeat(${dias.length}, minmax(4.65rem, 1fr))` }}>
        <div className="agenda-eixo" aria-hidden="true">
          {horas.map((hora, i) => <span key={hora} style={{ top: `${i / 15 * 100}%` }}>{hora}</span>)}
        </div>
        {dias.map((dia) => {
          const colunas: number[] = [];
          const itens = eventos.filter((e) => e.dia === dia && minutos(e.inicio) < FIM && minutos(e.fim) > INICIO)
            .map((evento) => {
              const inicio = minutos(evento.inicio);
              const fim = minutos(evento.fim);
              const livre = colunas.findIndex((ocupadaAte) => ocupadaAte <= inicio);
              const coluna = livre < 0 ? colunas.length : livre;
              colunas[coluna] = fim;
              return { evento, coluna, inicio: Math.max(INICIO, inicio), fim: Math.min(FIM, fim) };
            });
          return (
            <section className="agenda-coluna" key={dia}>
              <h3>{rotuloDia(dia)}</h3>
              <div className="agenda-horas">
                {itens.map(({ evento, coluna, inicio, fim }) => {
                  const { bloco } = evento;
                  const atributos = {
                    className: "agenda-evento",
                    "data-categoria": evento.categoria,
                    title: rotuloEvento(evento),
                    style: {
                      top: `${(inicio - INICIO) / (FIM - INICIO) * 100}%`,
                      height: `${(fim - inicio) / (FIM - INICIO) * 100}%`,
                      left: `${coluna / colunas.length * 100}%`,
                      width: `${100 / colunas.length}%`,
                    },
                  };
                  const conteudo = <><strong>{evento.titulo}</strong><span>{faixa(evento)}</span></>;
                  return bloco && selecionar ? (
                    <button key={evento.id} {...atributos} type="button" aria-label={rotuloEvento(evento)}
                      onClick={() => selecionar(bloco)}>{conteudo}</button>
                  ) : <div key={evento.id} {...atributos}>{conteudo}</div>;
                })}
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}

export function Calendario({ data, hoje, vista, navegar, eventos, prazos, selecionar, ocupado, rotuloImpressao }: {
  data: string; hoje: string; vista: Vista; navegar: (data: string, vista: Vista) => void;
  eventos: Evento[]; prazos: PrazoCalendario[]; selecionar?: (bloco: BlocoPlano) => void; ocupado?: boolean;
  rotuloImpressao?: string;
}) {
  const { de, ate } = intervaloDaVista(data, vista);
  const dias = diasDesde(de, vista === "Dia" ? 1 : vista === "Mês" ? 42 : 7);
  const periodo = vista === "Mês" ? formatarDia(data, { month: "long", year: "numeric" })
    : de === ate ? rotuloDia(de) : `${rotuloDia(de)} a ${rotuloDia(ate)}`;
  const horario = vista === "Dia" || vista === "Semana";

  function mover(delta: number) {
    navegar(vista === "Mês" ? proximoMes(data, delta) : somarDias(data, vista === "Dia" ? delta : 7 * delta), vista);
  }

  return (
    <section className="cartao calendario imprimivel" aria-label="Calendário do estudo" aria-busy={ocupado}>
      <div className="titulo-acoes">
        <div><h2>Calendário</h2><p className="secundario" aria-live="polite">{periodo}</p></div>
        <div className="acoes sem-impressao">
          <button type="button" className="botao" aria-label="Período anterior" onClick={() => mover(-1)}>←</button>
          <button type="button" className="botao" onClick={() => navegar(hoje, vista)}>Hoje</button>
          <button type="button" className="botao" aria-label="Próximo período" onClick={() => mover(1)}>→</button>
          <button type="button" className="botao" onClick={() => window.print()}>Imprimir A4</button>
        </div>
      </div>
      <div className="seletor sem-impressao" role="group" aria-label="Vista do calendário">
        {VISTAS.map((nome) => <button type="button" key={nome} aria-pressed={vista === nome}
          onClick={() => navegar(data, nome)}>{nome}</button>)}
      </div>
      <div className="sem-impressao">
        {ocupado ? <p role="status">Carregando eventos.</p> : horario ? (
          <>
            <GradeHoraria dias={dias} eventos={eventos} selecionar={selecionar} />
            {(prazos.length > 0 || eventos.some((e) => minutos(e.inicio) < INICIO || minutos(e.fim) > FIM)) && (
              <>
                <h3>Prazos e horários fora da grade</h3>
                <AgendaLista dias={dias} eventos={eventos.filter((e) => minutos(e.inicio) < INICIO || minutos(e.fim) > FIM)}
                  prazos={prazos} selecionar={selecionar} />
              </>
            )}
          </>
        ) : vista === "Mês" ? (
          <div className="agenda-mes">
            {dias.map((dia) => {
              const total = eventos.filter((e) => e.dia === dia).length + prazos.filter((p) => p.data === dia).length;
              return (
                <button type="button" key={dia} data-outro-mes={dia.slice(0, 7) !== data.slice(0, 7)}
                  aria-current={dia === hoje ? "date" : undefined} aria-label={`${rotuloDia(dia)}, ${total} eventos`}
                  onClick={() => navegar(dia, "Dia")}>
                  <strong>{Number(dia.slice(8))}</strong>
                  {total > 0 && <span>{total}<span className="sr-only"> eventos</span></span>}
                </button>
              );
            })}
          </div>
        ) : <AgendaLista dias={dias} eventos={eventos} prazos={prazos} selecionar={selecionar} />}
      </div>
      <div className="somente-impressao">
        {rotuloImpressao && <p>{rotuloImpressao}</p>}
        <AgendaLista dias={dias} eventos={eventos} prazos={prazos} />
      </div>
    </section>
  );
}

export function useVistaCalendario(padrao: Vista) {
  const [vista, definirVista] = useState<Vista>("Agenda");
  useEffect(() => {
    if (!window.matchMedia("(max-width: 680px)").matches) definirVista(padrao);
  }, [padrao]);
  return [vista, definirVista] as const;
}
