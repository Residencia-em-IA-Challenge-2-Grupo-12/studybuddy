export const FUSO_PADRAO = "America/Sao_Paulo";

export function hoje(fuso = FUSO_PADRAO): string {
  return new Intl.DateTimeFormat("sv-SE", { timeZone: fuso }).format(new Date());
}

function dataUTC(dia: string) {
  return new Date(`${dia}T00:00:00Z`);
}

export function somarDias(dia: string, delta: number): string {
  const data = dataUTC(dia);
  data.setUTCDate(data.getUTCDate() + delta);
  return data.toISOString().slice(0, 10);
}

export function segundaDaSemana(dia: string): string {
  return somarDias(dia, -((dataUTC(dia).getUTCDay() + 6) % 7));
}

export function diasDesde(inicio: string, quantidade: number): string[] {
  return Array.from({ length: quantidade }, (_, indice) => somarDias(inicio, indice));
}

export function formatarDia(dia: string, opcoes: Intl.DateTimeFormatOptions): string {
  return new Intl.DateTimeFormat("pt-BR", { ...opcoes, timeZone: "UTC" }).format(dataUTC(dia));
}

export function rotuloDia(dia: string): string {
  return formatarDia(dia, { weekday: "short", day: "2-digit", month: "2-digit" });
}
