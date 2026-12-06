/** Contratos do fluxo de estudo, espelhando api/app/modules/agentes/contratos.py.
 *  Datas e horas são strings ISO ("2026-11-30", "08:30") — o mesmo que o JSON carrega. */

export type Cronotipo = "matutino" | "vespertino" | "noturno";
export type CargaCognitiva = "alta" | "baixa";
export type Regra = "CONFLITO_AGENDA" | "INTEGRIDADE_CIRCADIANA" | "SOBRECARGA";

/** [inicio, fim) num dia. */
export type Janela = {
  dia: string;
  inicio: string;
  fim: string;
};

export type CheckIn = {
  energia: number; // 1..5
  horas_sono: number; // 0..24
  estresse: number; // 1..5
};

export type Material = {
  id: string;
  disciplina: string;
  titulo: string;
  carga: CargaCognitiva;
  horas_estimadas: number;
  dificuldade: number; // 1..5
  prazo: string | null;
};

export type ContextoEstudante = {
  estudante_id: string;
  cronotipo: Cronotipo;
  semana_inicio: string;
  livres: Janela[];
  ocupados: Janela[];
  picos: Janela[];
  vales: Janela[];
  sono: Janela[];
  refeicoes: Janela[];
  materiais: Material[];
  checkin: CheckIn;
  indice_capacidade: number; // 0..1
};

export type BlocoEstudo = {
  id: string;
  dia: string;
  inicio: string;
  fim: string;
  disciplina: string;
  material_id: string;
  carga: CargaCognitiva;
  tecnica: string;
  foco_min: number;
  pausa_min: number;
  justificativa?: string;
  fontes?: string[];
};

export type PropostaGrade = {
  estudante_id: string;
  semana_inicio: string;
  modo: "normal" | "reducao_danos";
  blocos: BlocoEstudo[];
  fora_da_grade: string[];
  iteracao: number;
};

export type Violacao = {
  regra: Regra;
  dia: string;
  bloco_id: string | null;
  mensagem: string;
  excesso_min?: number | null;
};

export type ResultadoValidacao = {
  status: "APROVADO" | "REPROVADO";
  violacoes: Violacao[];
};

export type MensagemFinal = {
  markdown: string;
  tom: string;
  links: string[];
};

/** O que o onboarding coleta. Só horários, sem datas: o Research é quem distribui pelos dias da
 *  semana e quebra a janela na meia-noite (o contrato não deixa uma `Janela` cruzar o dia).
 *  `picos`, `vales`, `ocupados` e `indice_capacidade` também são derivados lá. */
export type EntradaOnboarding = {
  cronotipo: Cronotipo;
  sono: { inicio: string; fim: string };
  refeicoes: { cafe: string; almoco: string; jantar: string };
  agendaConectada: boolean;
};

/** Escalas coletadas pela tela e enviadas ao check-in diário. */
export type EscalasCheckIn = {
  humor: number;
  estresse: number;
  sono: number;
  fadiga: number;
};

export type ContextoFluxo = Pick<ContextoEstudante, "estudante_id" | "cronotipo" | "semana_inicio"> & {
  agenda_conectada?: boolean;
  fuso_horario?: string;
};

/** Retorno da confirmação do plano no produto (`POST /fluxo/confirmar`, ADR-0007). */
export type ConfirmacaoPlanoResposta = {
  confirmado: boolean;
  destino: "produto";
  escrito_no_google_calendar: false;
  semana_inicio: string;
  blocos_salvos: number;
  confirmado_em: string;
};
