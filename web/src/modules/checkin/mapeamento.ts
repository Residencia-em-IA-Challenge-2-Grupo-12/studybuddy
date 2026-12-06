import type { CheckinDiarioIn } from "@/lib/contrato-jornada";
import type { EscalasCheckIn } from "@/modules/fluxo/types";

/** As quatro escalas seguem para a jornada. O servidor deriva energia e preserva as horas medidas. */
export function paraCheckinDiario(escalas: EscalasCheckIn, horasSono: number): CheckinDiarioIn {
  return {
    humor: escalas.humor,
    estresse: escalas.estresse,
    qualidade_sono: escalas.sono,
    fadiga: escalas.fadiga,
    horas_sono: horasSono,
  };
}
