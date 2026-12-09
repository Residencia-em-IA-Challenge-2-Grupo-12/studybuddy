import { ApiError, api } from "@/lib/api";
import type {
  CheckinDiarioIn, CheckinDiarioOut, ConfirmarPlanoIn, ConfirmarPlanoOut, CriarPreviaIn,
  CadastroIn, CadastroOut, LoginIn, MaterialCriacaoIn, MaterialOut, PerfilIn, PerfilProntidaoOut, PreviaPlanoOut,
  SessaoOut, TurnoIn, TurnoOut, CalendarioIntervaloOut, CheckinsOut, CheckinSessaoIn, CheckinSessaoOut,
  CompromissosIn, CompromissosOut, ConexaoAgendaOut, ConsentimentoLGPDIn, ConsentimentoLLMIn,
  ConsentimentoLLMOut, ExportacaoDadosOut, FonteDetalheOut, GoogleIniciarOut, PlanoConfirmadoOut,
} from "@/lib/contrato-jornada";

import type { ContextoFluxo, Material } from "@/modules/fluxo/types";

import { hoje, segundaDaSemana } from "./datas";

export const corpoJson = (dados: unknown, method = "POST"): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(dados),
});

export function novoIdentificador(): string {
  return globalThis.crypto?.randomUUID?.() ?? `j-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}

export async function carregarContexto(entrada: PerfilIn): Promise<ContextoFluxo> {
  const perfil = await api<PerfilProntidaoOut>("/api/v1/eu/perfil", corpoJson(entrada, "PUT"));
  return {
    estudante_id: perfil.estudante_id,
    cronotipo: entrada.cronotipo,
    semana_inicio: segundaDaSemana(hoje(perfil.perfil?.fuso_horario)),
    fuso_horario: perfil.perfil?.fuso_horario,
    agenda_conectada: perfil.agenda_conectada,
  };
}

export function enviarCheckin(checkin: CheckinDiarioIn, data: string): Promise<CheckinDiarioOut> {
  return api<CheckinDiarioOut>(`/api/v1/checkins/diarios/${data}`, corpoJson(checkin, "PUT"));
}

const CAMINHO_MATERIAIS = "/api/v1/materiais";

export function listarMateriais(): Promise<MaterialOut[]> {
  return api<MaterialOut[]>(CAMINHO_MATERIAIS);
}

export async function enviarMateriais(materiais: Material[], removidos: string[]): Promise<MaterialOut[]> {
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

export function carregarPlano(semana = segundaDaSemana(hoje())): Promise<PreviaPlanoOut> {
  const entrada: CriarPreviaIn = { semana_inicio: semana };
  return api<PreviaPlanoOut>("/api/v1/planos/previas", corpoJson(entrada));
}

export function confirmarPlano(
  previa: PreviaPlanoOut,
  clientRequestId: string,
  sincronizar: boolean,
  secao: ConfirmarPlanoIn["secao"] = "semana_atual",
): Promise<ConfirmarPlanoOut> {
  const entrada: ConfirmarPlanoIn = {
    client_request_id: clientRequestId,
    revisao_entrada: previa.revisao_entrada,
    digest_agenda: previa.digest_agenda,
    aprovacao_humana_explicita: true,
    sincronizar_agenda: sincronizar,
    secao,
  };
  return api<ConfirmarPlanoOut>(`/api/v1/planos/${previa.previa_id}/confirmar`, corpoJson(entrada));
}

export function recalcularPlano(previaId: string): Promise<PreviaPlanoOut> {
  return api<PreviaPlanoOut>(`/api/v1/planos/${previaId}/recalcular`, { method: "POST" });
}

export const cadastrarNaJornada = (dados: CadastroIn) =>
  api<CadastroOut>("/api/v1/auth/cadastro", corpoJson(dados));

export const entrarNaJornada = (dados: LoginIn) =>
  api<SessaoOut>("/api/v1/auth/login", corpoJson(dados));

export const obterPerfilDaJornada = () => api<PerfilProntidaoOut>("/api/v1/eu");

export const sairDaJornada = () => api<void>("/api/v1/auth/sessao", { method: "DELETE" });

const intervalo = (de: string, ate: string) => new URLSearchParams({ de, ate });

export const obterCalendario = (de: string, ate: string) =>
  api<CalendarioIntervaloOut>(`/api/v1/calendario?${intervalo(de, ate)}`);

export const obterPlano = (semana: string) =>
  api<PlanoConfirmadoOut>(`/api/v1/planos?${new URLSearchParams({ semana })}`).catch((erro: unknown) => {
    if (erro instanceof ApiError && erro.status === 404 && erro.erro?.codigo === "NAO_ENCONTRADO") return null;
    throw erro;
  });

export const obterCheckins = (de: string, ate: string) =>
  api<CheckinsOut>(`/api/v1/checkins?${intervalo(de, ate)}`);

export const registrarSessao = (id: string, dados: CheckinSessaoIn) =>
  api<CheckinSessaoOut>(`/api/v1/checkins/sessoes/${encodeURIComponent(id)}`, corpoJson(dados, "PUT"));

export const listarCompromissos = () => api<CompromissosOut>("/api/v1/eu/compromissos");

export const salvarCompromissos = (dados: CompromissosIn) =>
  api<CompromissosOut>("/api/v1/eu/compromissos", corpoJson(dados, "PUT"));

export const conectarCalendarPit = () =>
  api<ConexaoAgendaOut>("/api/v1/agenda/calendarpit/conectar", { method: "POST" });

export const desconectarAgenda = () => api<void>("/api/v1/agenda/conexao", { method: "DELETE" });

export const enviarTurno = (dados: TurnoIn) => api<TurnoOut>("/api/v1/mentor/turnos", corpoJson(dados));

export const obterFonte = (id: string) => api<FonteDetalheOut>(`/api/v1/fontes/${encodeURIComponent(id)}`);

export const exportarDados = () => api<ExportacaoDadosOut>("/api/v1/eu/exportacao");

export const atualizarConsentimentoLLM = (dados: ConsentimentoLLMIn) =>
  api<ConsentimentoLLMOut>("/api/v1/eu/consentimentos/llm", corpoJson(dados, "PUT"));

export const apagarConta = () => api<void>("/api/v1/eu", { method: "DELETE" });

export const iniciarGoogle = () =>
  api<GoogleIniciarOut>("/api/v1/auth/google/iniciar", { credentials: "include" });

export const trocarCodigoGoogle = (codigo: string) =>
  api<SessaoOut>("/api/v1/auth/google/trocar", corpoJson({ codigo }));

export const aceitarLGPD = (dados: ConsentimentoLGPDIn) =>
  api<PerfilProntidaoOut>("/api/v1/auth/lgpd/consentir", corpoJson(dados));
