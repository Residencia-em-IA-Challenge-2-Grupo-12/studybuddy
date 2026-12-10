import type { ReactNode } from "react";

/** Renderizador mínimo de markdown, sem dependência e sem `dangerouslySetInnerHTML`.
 *  Cobre o que `MensagemFinal.markdown` e as respostas do assistente usam: títulos, parágrafos, listas com
 *  "- ", "* " ou "1." e, na linha, negrito e link. Linhas de tipos diferentes separam blocos, com ou sem linha vazia. */
const TOKEN = /(\*\*([^*]+)\*\*)|(\[([^\]]+)\]\(([^)]+)\))/g;

/** Só http(s) e mailto viram link; qualquer outro esquema (javascript:, data:…) vira texto. */
function hrefSeguro(url: string): string | null {
  try {
    const { protocol } = new URL(url.trim());
    return ["http:", "https:", "mailto:"].includes(protocol) ? url.trim() : null;
  } catch {
    return null;
  }
}

function emLinha(texto: string, links: boolean): ReactNode[] {
  const nos: ReactNode[] = [];
  let ultimo = 0;

  for (const achado of texto.matchAll(TOKEN)) {
    const inicio = achado.index ?? 0;
    if (inicio > ultimo) nos.push(texto.slice(ultimo, inicio));

    if (achado[2]) {
      nos.push(<strong key={inicio}>{achado[2]}</strong>);
    } else if (achado[4]) {
      const href = links ? hrefSeguro(achado[5]) : null;
      nos.push(
        href ? (
          <a key={inicio} href={href} target="_blank" rel="noreferrer">
            {achado[4]}
          </a>
        ) : (
          achado[4]
        ),
      );
    }
    ultimo = inicio + achado[0].length;
  }

  if (ultimo < texto.length) nos.push(texto.slice(ultimo));
  return nos;
}

type Bloco = { tipo: "titulo" | "lista" | "numerada" | "paragrafo"; linhas: string[]; inicio?: number };

const TITULO = /^#{1,6}\s+(.*?)\s*#*$/;
const ITEM = /^\s*[-*]\s+(.*)$/;
const NUMERADO = /^\s*(\d+)[.)]\s+(.*)$/;

function separar(texto: string): Bloco[] {
  const blocos: Bloco[] = [];
  let aberto = false; // a linha anterior não era vazia, então o bloco ainda pode crescer

  for (const linha of texto.split("\n")) {
    if (!linha.trim()) {
      aberto = false;
      continue;
    }
    const anterior = blocos.at(-1);
    const titulo = linha.match(TITULO);
    const item = linha.match(ITEM);
    const numerado = linha.match(NUMERADO);

    if (titulo) blocos.push({ tipo: "titulo", linhas: [titulo[1]] });
    else if (item) {
      if (anterior?.tipo === "lista") anterior.linhas.push(item[1]);
      else blocos.push({ tipo: "lista", linhas: [item[1]] });
    } else if (numerado) {
      if (anterior?.tipo === "numerada") anterior.linhas.push(numerado[2]);
      else blocos.push({ tipo: "numerada", linhas: [numerado[2]], inicio: Number(numerado[1]) });
    } else if (aberto && anterior && anterior.tipo !== "titulo") {
      anterior.linhas[anterior.linhas.length - 1] += ` ${linha.trim()}`;
    } else blocos.push({ tipo: "paragrafo", linhas: [linha.trim()] });
    aberto = true;
  }
  return blocos;
}

export function Markdown({ texto, links = true }: { texto: string; links?: boolean }) {
  return (
    <>
      {separar(texto).map(({ tipo, linhas, inicio }, indice) => {
        if (tipo === "titulo") return <h3 key={indice}>{emLinha(linhas[0], links)}</h3>;
        if (tipo === "paragrafo") return <p key={indice}>{emLinha(linhas[0], links)}</p>;
        const itens = linhas.map((linha, posicao) => <li key={posicao}>{emLinha(linha, links)}</li>);
        return tipo === "lista"
          ? <ul key={indice} className="mensagem__lista">{itens}</ul>
          : <ol key={indice} className="mensagem__lista" start={inicio}>{itens}</ol>;
      })}
    </>
  );
}
