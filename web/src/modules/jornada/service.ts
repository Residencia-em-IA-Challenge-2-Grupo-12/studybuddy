import { api } from "@/lib/api";
import type {
  CheckinDiarioIn, CheckinDiarioOut, ConfirmarPlanoIn, ConfirmarPlanoOut, CriarPreviaIn,
  CadastroIn, CadastroOut, LoginIn, MaterialCriacaoIn, MaterialOut, PerfilIn, PerfilProntidaoOut, PreviaPlanoOut,
  SessaoOut, TurnoIn, TurnoOut,
} from "@/lib/contrato-jornada";
import { MODO } from "@/lib/modo";
import { exigirPermitido } from "@/lib/veredito";

import type { CheckIn, ContextoFluxo, EntradaOnboarding, Material } from "@/modules/fluxo/types";

export const corpoJson = (dados: unknown, method = "POST"): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(dados),
});

export function novoIdentificador(): string {
  return globalThis.crypto?.randomUUID?.() ?? `j-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}

function hoje(fuso = "America/Sao_Paulo"): string {
  return new Intl.DateTimeFormat("sv-SE", { timeZone: fuso }).format(new Date());
}

function inicioDaSemana(fuso?: string): string {
  const dia = new Date(`${hoje(fuso)}T00:00:00Z`);
  dia.setUTCDate(dia.getUTCDate() - ((dia.getUTCDay() + 6) % 7));
  return dia.toISOString().slice(0, 10);
}

// Os cenários de recusa usam o mesmo DTO discriminado do mentor.
async function verificarCenarioMock() {
  if (MODO !== "mock") return;
  const turno: TurnoIn = { client_turn_id: novoIdentificador(), acao: "mensagem", texto: "Organizar estudo" };
  exigirPermitido(await api<TurnoOut>("/api/v1/mentor/turnos", corpoJson(turno)));
}

export async function carregarContexto(entrada: EntradaOnboarding): Promise<ContextoFluxo> {
  await verificarCenarioMock();
  const dados: PerfilIn = { cronotipo: entrada.cronotipo, sono: entrada.sono, refeicoes: entrada.refeicoes };
  const perfil = await api<PerfilProntidaoOut>("/api/v1/eu/perfil", corpoJson(dados, "PUT"));
  return {
    estudante_id: perfil.estudante_id,
    cronotipo: entrada.cronotipo,
    semana_inicio: inicioDaSemana(perfil.perfil?.fuso_horario),
    fuso_horario: perfil.perfil?.fuso_horario,
    agenda_conectada: MODO === "mock" ? entrada.agendaConectada : perfil.agenda_conectada,
  };
}

export async function enviarCheckin(checkin: CheckinDiarioIn, fuso?: string): Promise<CheckIn> {
  await verificarCenarioMock();
  const dia = hoje(fuso);
  const diario = await api<CheckinDiarioOut>(`/api/v1/checkins/diarios/${dia}`, corpoJson(checkin, "PUT"));
  if (diario.energia === null || diario.estresse === null || diario.horas_sono === null) {
    throw new Error("O check-in precisa das escalas e das horas de sono para continuar.");
  }
  return { energia: diario.energia, estresse: diario.estresse, horas_sono: diario.horas_sono };
}

const CAMINHO_MATERIAIS = "/api/v1/materiais";

export function listarMateriais(): Promise<MaterialOut[]> {
  return api<MaterialOut[]>(CAMINHO_MATERIAIS);
}

export async function enviarMateriais(materiais: Material[], removidos: string[]): Promise<MaterialOut[]> {
  await verificarCenarioMock();
  const existentes = new Set((await listarMateriais()).map((material) => material.id));
  for (const { id, ...campos } of materiais) {
    if (existentes.has(id)) {
      await api<MaterialOut>(`${CAMINHO_MATERIAIS}/${id}`, corpoJson(campos, "PUT"));
    } else {
      const novo: MaterialCriacaoIn = { ...campos, id };
      await api<MaterialOut>(CAMINHO_MATERIAIS, corpoJson(novo));
    }
  }
  for (const id of removidos) {
    if (existentes.has(id)) await api<void>(`${CAMINHO_MATERIAIS}/${id}`, { method: "DELETE" });
  }
  return listarMateriais();
}

export async function carregarPlano(fuso?: string): Promise<PreviaPlanoOut> {
  await verificarCenarioMock();
  const entrada: CriarPreviaIn = { semana_inicio: inicioDaSemana(fuso) };
  return api<PreviaPlanoOut>("/api/v1/planos/previas", corpoJson(entrada));
}

export async function confirmarPlano(
  previa: PreviaPlanoOut,
  clientRequestId: string,
  sincronizar: boolean,
): Promise<ConfirmarPlanoOut> {
  await verificarCenarioMock();
  const entrada: ConfirmarPlanoIn = {
    client_request_id: clientRequestId,
    revisao_entrada: previa.revisao_entrada,
    digest_agenda: previa.digest_agenda,
    aprovacao_humana_explicita: true,
    sincronizar_agenda: sincronizar,
  };
  return api<ConfirmarPlanoOut>(`/api/v1/planos/${previa.previa_id}/confirmar`, corpoJson(entrada));
}

export async function recalcularPlano(previaId: string): Promise<PreviaPlanoOut> {
  await verificarCenarioMock();
  return api<PreviaPlanoOut>(`/api/v1/planos/${previaId}/recalcular`, { method: "POST" });
}

export const cadastrarNaJornada = (dados: CadastroIn) =>
  api<CadastroOut>("/api/v1/auth/cadastro", corpoJson(dados));

export const entrarNaJornada = (dados: LoginIn) =>
  api<SessaoOut>("/api/v1/auth/login", corpoJson(dados));

export const obterPerfilDaJornada = () => api<PerfilProntidaoOut>("/api/v1/eu");

export const sairDaJornada = () => api<void>("/api/v1/auth/sessao", { method: "DELETE" });
