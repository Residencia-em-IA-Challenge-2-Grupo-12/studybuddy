export function deslocar(data: string, dias: number) {
  const dia = new Date(data + "T00:00:00Z");
  dia.setUTCDate(dia.getUTCDate() + dias);
  return dia.toISOString().slice(0, 10);
}

export function segundaDaSemana(data: string) {
  return deslocar(data, -((new Date(data + "T00:00:00Z").getUTCDay() + 6) % 7));
}
