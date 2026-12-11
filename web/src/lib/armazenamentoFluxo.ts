export const chaveFluxo = (estudante: string) => `studybuddy.fluxo.v2:${estudante}`;
export const chaveRevisao = (estudante: string) => `studybuddy.plano.revisao.v2:${estudante}`;

export function limparRevisaoArmazenada(estudante: string | null): void {
  try {
    window.sessionStorage.removeItem("studybuddy.plano.revisao.v1");
    if (estudante) window.sessionStorage.removeItem(chaveRevisao(estudante));
  } catch {
    // sessionStorage indisponível
  }
}

export function limparFluxoArmazenado(estudante: string | null): void {
  try {
    window.localStorage.removeItem("studybuddy.fluxo.v1");
    if (estudante) window.localStorage.removeItem(chaveFluxo(estudante));
  } catch {
    // localStorage indisponível
  }
  limparRevisaoArmazenada(estudante);
}
