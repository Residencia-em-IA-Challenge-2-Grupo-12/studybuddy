import type { Referencia } from "./types";

/** Referência da fonte `id` (nome completo ou só o ID citado, como `artigo_05` ou `artigo_<hash>`). */
export function acharReferencia(id: string, referencias: Referencia[]): Referencia | undefined {
  const alvo = id.toLowerCase();
  return referencias.find((r) => {
    const fonte = r.fonte.toLowerCase();
    return fonte === alvo || fonte.startsWith(`${alvo}_`);
  });
}

/** "Título (2024)", ou o nome da fonte quando o índice não tem o título (os 20 resumos antigos). */
export function rotulo(id: string, referencias: Referencia[], fontes: string[] = []): string {
  const ref = acharReferencia(id, referencias);
  if (ref?.titulo) return ref.ano ? `${ref.titulo} (${ref.ano})` : ref.titulo;
  return ref?.fonte ?? fontes.find((nome) => nome === id || nome.startsWith(`${id}_`)) ?? id;
}

/** Link para conferir o artigo: o DOI quando houver, senão a URL do PDF. */
export function linkDaReferencia(ref: Referencia): string | null {
  if (ref.doi) return `https://doi.org/${ref.doi}`;
  return ref.url && /^https?:\/\//.test(ref.url) ? ref.url : null;
}
