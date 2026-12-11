/**
 * Destino depois de entrar: só caminhos internos do app.
 *
 * O `?volta=` vem da URL e qualquer um pode montá-la. Checar só `startsWith("/")` deixa passar
 * `//site.com` e `/\site.com`, que o navegador trata como outro domínio (redirecionamento aberto).
 * Por isso o caminho é resolvido contra uma origem fixa e recusado se sair dela.
 */
export function destinoInterno(volta: string | null | undefined, padrao = "/hoje"): string {
  if (!volta || !volta.startsWith("/")) return padrao;
  const base = "http://studybuddy.interno";
  try {
    const url = new URL(volta, base);
    if (
      url.origin !== base ||
      url.pathname.startsWith("//") ||
      url.pathname === "/entrar" ||
      url.pathname === "/entrar/" ||
      url.pathname === "/cadastro" ||
      url.pathname === "/cadastro/"
    ) {
      return padrao;
    }
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return padrao;
  }
}

export function urlEntrada(volta: string): string {
  return `/entrar?volta=${encodeURIComponent(destinoInterno(volta))}`;
}
