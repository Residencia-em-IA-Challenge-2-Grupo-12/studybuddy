export function sanitizarVolta(volta: string, origin: string): string {
  const padrao = "/onboarding";
  if (!volta.startsWith("/") || /^\/[\t\n\r]*[/\\]/.test(volta)) return padrao;

  try {
    const url = new URL(volta, origin);
    return url.origin === origin ? volta : padrao;
  } catch {
    return padrao;
  }
}
