"use client";

import { useEffect, useState } from "react";

type Compromisso = {
  id: string;
  titulo: string;
  dias: string;
  inicio: string;
  fim: string;
};

const CHAVE = "studybuddy.compromissos.v1";

const INICIAIS: Compromisso[] = [
  { id: "aulas", titulo: "Aulas", dias: "Seg a Sex", inicio: "08:00", fim: "12:00" },
  { id: "academia", titulo: "Academia", dias: "Seg a Sex", inicio: "17:00", fim: "19:00" },
  { id: "sono", titulo: "Sono", dias: "Todos os dias", inicio: "22:00", fim: "06:00" },
];

type ItemAgenda = {
  hora: string;
  titulo: string;
  meta: string;
  cor: string;
};

type DiaAgenda = {
  rotulo: string;
  hoje?: boolean;
  cheio?: string;
  itens: ItemAgenda[];
};

const SEMANA: DiaAgenda[] = [
  {
    rotulo: "Hoje · segunda, 30 de novembro",
    hoje: true,
    itens: [
      { hora: "08:00", titulo: "Cálculo I", meta: "Sessão de estudo · pico de energia", cor: "var(--acento)" },
      { hora: "13:00", titulo: "Inglês", meta: "Sessão de estudo · carga baixa", cor: "var(--acento)" },
    ],
  },
  {
    rotulo: "Terça, 1 de dezembro",
    itens: [
      { hora: "08:00", titulo: "Programação", meta: "Sessão de estudo · active recall", cor: "var(--acento)" },
    ],
  },
  {
    rotulo: "Quarta, 2 de dezembro",
    cheio: "Prova de Cálculo I e mais duas sessões. Considere reduzir a carga.",
    itens: [
      { hora: "08:00", titulo: "Prova de Cálculo I", meta: "Prazo · limites e derivadas", cor: "var(--atencao)" },
      { hora: "13:00", titulo: "Cálculo I · revisão", meta: "Sessão de estudo", cor: "var(--acento)" },
    ],
  },
  {
    rotulo: "Quinta, 3 de dezembro",
    itens: [
      { hora: "13:00", titulo: "História", meta: "Sessão de estudo · leitura com resumo", cor: "var(--acento)" },
    ],
  },
  {
    rotulo: "Sexta, 4 de dezembro",
    itens: [
      { hora: "23:59", titulo: "Resenha de História", meta: "Prazo · entrega", cor: "var(--atencao)" },
    ],
  },
  {
    rotulo: "Sábado, 5 de dezembro",
    itens: [
      { hora: "10:00", titulo: "Revisão da semana", meta: "Revisão espaçada", cor: "var(--sucesso)" },
    ],
  },
  {
    rotulo: "Domingo, 6 de dezembro",
    itens: [
      { hora: "23:59", titulo: "Prova de Estatística", meta: "Prazo · prova", cor: "var(--atencao)" },
    ],
  },
];

function novoId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `c-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

export default function CompromissosPage() {
  const [itens, setItens] = useState<Compromisso[]>(INICIAIS);
  const [titulo, setTitulo] = useState("");
  const [dias, setDias] = useState("Seg a Sex");
  const [inicio, setInicio] = useState("08:00");
  const [fim, setFim] = useState("12:00");

  useEffect(() => {
    try {
      const salvo = window.localStorage.getItem(CHAVE);
      if (!salvo) return;
      const lido = JSON.parse(salvo) as unknown;
      if (Array.isArray(lido)) setItens(lido as Compromisso[]);
    } catch {
      // sem localStorage, mantém os compromissos iniciais
    }
  }, []);

  useEffect(() => {
    try {
      window.localStorage.setItem(CHAVE, JSON.stringify(itens));
    } catch {
      // a tela continua funcionando sem persistência
    }
  }, [itens]);

  function adicionar(evento: React.FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    if (titulo.trim() === "" || inicio === fim) return;
    setItens((atuais) => [
      ...atuais,
      { id: novoId(), titulo: titulo.trim(), dias, inicio, fim },
    ]);
    setTitulo("");
  }

  function remover(id: string) {
    setItens((atuais) => atuais.filter((item) => item.id !== id));
  }

  return (
    <main className="pagina">
      <header className="cabecalho">
        <h1>Compromissos</h1>
        <p className="cabecalho__linha secundario">
          Rotina fixa e prazos de hoje e dos próximos 7 dias. O plano respeita essas janelas.
        </p>
      </header>

      <div className="compromissos">
        <section aria-labelledby="titulo-fixos">
          <h2 id="titulo-fixos" className="plano__subtitulo">
            Compromissos fixos
          </h2>
          <p className="texto-menor secundario">
            Aulas, treino e sono bloqueiam o plano toda semana.
          </p>

          {itens.length === 0 ? (
            <div className="compromissos__vazio" style={{ marginTop: "1rem" }}>
              <p className="texto-menor secundario">
                Nenhum compromisso cadastrado. Adicione sua rotina para o plano não marcar estudo
                em cima dela.
              </p>
            </div>
          ) : (
            <ul className="compromissos__lista" style={{ marginTop: "1rem" }}>
              {itens.map((item) => (
                <li key={item.id} className="compromisso">
                  <span className="compromisso__letra" aria-hidden="true">
                    {item.titulo.charAt(0).toUpperCase()}
                  </span>
                  <span>
                    <span className="compromisso__titulo">{item.titulo}</span>
                    <br />
                    <span className="compromisso__meta">
                      {item.dias} · {item.inicio}–{item.fim} · recorrente
                    </span>
                  </span>
                  <button
                    type="button"
                    className="botao botao--secundario"
                    onClick={() => remover(item.id)}
                  >
                    Remover
                  </button>
                </li>
              ))}
            </ul>
          )}

          <form className="compromissos__form" onSubmit={adicionar} style={{ marginTop: "1.5rem" }}>
            <h3 className="texto-menor">Novo compromisso fixo</h3>
            <div className="campo__linha">
              <label className="campo__etiqueta campo__etiqueta--larga">
                Título
                <input
                  className="entrada"
                  value={titulo}
                  onChange={(evento) => setTitulo(evento.target.value)}
                  placeholder="Ex.: Aulas da faculdade"
                />
              </label>
              <label className="campo__etiqueta">
                Dias
                <select className="entrada" value={dias} onChange={(evento) => setDias(evento.target.value)}>
                  <option>Seg a Sex</option>
                  <option>Sábado e domingo</option>
                  <option>Todos os dias</option>
                </select>
              </label>
            </div>
            <div className="campo__linha">
              <label className="campo__etiqueta">
                Início
                <input
                  type="time"
                  className="entrada"
                  value={inicio}
                  onChange={(evento) => setInicio(evento.target.value)}
                />
              </label>
              <label className="campo__etiqueta">
                Fim
                <input
                  type="time"
                  className="entrada"
                  value={fim}
                  onChange={(evento) => setFim(evento.target.value)}
                />
              </label>
            </div>
            <div className="acoes">
              <button type="submit" className="botao botao--principal" disabled={titulo.trim() === ""}>
                Adicionar compromisso
              </button>
            </div>
          </form>
        </section>

        <section aria-labelledby="titulo-agenda">
          <h2 id="titulo-agenda" className="plano__subtitulo">
            Próximos 7 dias
          </h2>
          <p className="texto-menor secundario">
            Prazos e sessões agrupados por dia, não em sete blocos lado a lado.
          </p>

          <div className="agenda-7" style={{ marginTop: "1rem" }}>
            {SEMANA.map((dia) => (
              <div key={dia.rotulo} className="agenda-7__dia">
                <h3>{dia.rotulo}</h3>
                {dia.cheio ? <p className="dia-cheio">{dia.cheio}</p> : null}
                {dia.itens.map((item) => (
                  <div key={`${dia.rotulo}-${item.hora}-${item.titulo}`} className="agenda-7__item">
                    <span className="agenda-7__hora">{item.hora}</span>
                    <span className="agenda-7__faixa" style={{ background: item.cor }} aria-hidden="true" />
                    <span className="agenda-7__corpo">
                      <strong>{item.titulo}</strong>
                      <span>{item.meta}</span>
                    </span>
                  </div>
                ))}
              </div>
            ))}
          </div>
        </section>
      </div>
    </main>
  );
}
