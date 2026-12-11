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

export type CheckInRegistrado = CheckIn & {
  indice_capacidade: number;
  data_referencia: string;
  humor: number | null;
  qualidade_sono: number | null;
  fadiga: number | null;
};

export type UltimoCheckIn = Omit<CheckInRegistrado, keyof CheckIn> & { checkin: CheckIn };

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
  bloco_ocorrencia_id?: string | null;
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
  nome?: string;
  cronotipo: Cronotipo;
  sono: { inicio: string; fim: string };
  refeicoes: { cafe: string | null; almoco: string; jantar: string; duracao_min?: number; incluir_cafe?: boolean };
  agendaConectada: boolean;
  expediente_inicio?: string;
  expediente_fim?: string;
};

/** Escalas da jornada. A API registra humor, qualidade do sono e fadiga quando informados. */
export type EscalasCheckIn = {
  humor: number; // 1..5
  estresse: number; // 1..5
  sono: number; // 1..5 (qualidade)
  fadiga: number; // 1..5
};

/** Uma etapa do Maestro (guardrails, Research, Analysis, Validation, Communication) e quanto levou. */
export type EventoRastro = {
  agente: string;
  acao: string;
  detalhe: string;
  segundos: number;
};

/** Resposta de `POST /fluxo/plano` (Maestro, [8.6]). Os campos além de proposta e validação são
 *  opcionais para o mock e um servidor anterior continuarem válidos. */
export type PlanoResposta = {
  proposta: PropostaGrade | null;
  validacao: ResultadoValidacao | null;
  mensagem?: MensagemFinal | null;
  aprovado?: boolean;
  iteracoes?: number;
  diretiva?: { intencao: string; rota: string; iteracao: number } | null;
  rastro?: EventoRastro[];
};

/** Resposta de `POST /fluxo/plano/recalcular` ([8.7]): uma proposta, nunca gravada. Aceitar é confirmar
 *  a proposta; recusar é não fazer nada, e o plano confirmado continua o mesmo. */
export type RecalculoResposta = {
  plano: PlanoResposta;
  mudancas: string[];
  plano_atual: PropostaGrade | null;
  /** false: a proposta tem os mesmos blocos do plano confirmado. */
  mudou: boolean;
  gravado: false;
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

/** Registro de sessão de estudo concluída (`GET /fluxo/historico`, `POST /fluxo/sessoes/concluir`). */
export type RegistroHistoricoEstudo = {
  id: string;
  estudante_id?: string;
  material_id: string;
  dia: string;
  minutos_estudados: number;
  planejado_min: number | null;
  bloco_ocorrencia_id: string | null;
  tecnica: string;
  concluido: boolean;
};

export type SessaoConcluirPayload = {
  id?: string;
  material_id: string;
  dia?: string;
  minutos_estudados: number;
  planejado_min?: number;
  bloco_ocorrencia_id?: string;
  tecnica?: string;
  concluido?: boolean;
};

/** Prazo próximo de material ou meta (`GET /fluxo/prazos/proximos`). */
export type PrazoItem = {
  id: string;
  origem: "material" | "meta";
  titulo: string;
  disciplina: string | null;
  prazo: string;
  dias_restantes: number;
  dificuldade: number | null;
  carga: CargaCognitiva | null;
  horas_estimadas: number | null;
};

export type PlanoConfirmadoSalvo = {
  estudante_id?: string;
  semana_inicio: string;
  proposta: PropostaGrade;
  confirmado_em: string;
};
