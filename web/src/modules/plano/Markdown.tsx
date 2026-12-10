import type { ReactNode } from "react";

/** Renderizador mínimo de markdown, sem dependência e sem `dangerouslySetInnerHTML`.
 *  Cobre o que `MensagemFinal.markdown` usa hoje: parágrafos, listas com "- " e, na linha,
 *  negrito e link. */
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

export function Markdown({ texto, links = true }: { texto: string; links?: boolean }) {
  const blocos = texto.split(/\n{2,}/).filter((bloco) => bloco.trim() !== "");

  return (
    <>
      {blocos.map((bloco, indice) => {
        const linhas = bloco.split("\n").filter((linha) => linha.trim() !== "");
        const ehLista = linhas.every((linha) => linha.startsWith("- "));

        if (ehLista) {
          return (
            <ul key={indice} className="mensagem__lista">
              {linhas.map((linha, posicao) => (
                <li key={posicao}>{emLinha(linha.slice(2), links)}</li>
              ))}
            </ul>
          );
        }

        return <p key={indice}>{emLinha(linhas.join(" "), links)}</p>;
      })}
    </>
  );
}
