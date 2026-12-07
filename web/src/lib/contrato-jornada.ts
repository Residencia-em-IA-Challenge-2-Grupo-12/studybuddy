// Gerado por scripts/gerar-contrato-jornada.py a partir do OpenAPI.

export type AcaoEscrita = {
  event_id: string;
  bloco_ocorrencia_id: string;
  etag_observado: string | null;
};

export type AvisoValidacao = {
  codigo: string;
  mensagem: string;
  severidade?: "info" | "aviso";
  dia?: string | null;
  disciplina?: string | null;
  blocos_ids?: Array<string>;
};

export type BlocoPlano = {
  id: string;
  dia: string;
  inicio: string;
  fim: string;
  disciplina: string;
  material_id: string;
  carga: "alta" | "baixa";
  tecnica: string;
  foco_min: number;
  pausa_min: number;
  justificativa?: string;
  fontes?: Array<string>;
  bloco_ocorrencia_id: string;
  alinhamento: "preferido" | "aceitavel" | "fallback_vale";
  motivo_escolha: string;
  preset_id?: string | null;
  card_id?: string | null;
};

export type CadastroIn = {
  nome: string;
  email: string;
  senha: string;
  consentimento_lgpd: ConsentimentoLGPDIn;
};

export type CadastroOut = {
  estudante_id: string;
};

export type CalendarioIntervaloOut = {
  fuso_horario: string;
  ocupados: Array<JanelaHTTP>;
  prazos: Array<PrazoCalendario>;
  blocos_confirmados: Array<BlocoPlano>;
};

export type CheckinDiarioIn = {
  humor?: number | null;
  estresse?: number | null;
  qualidade_sono?: number | null;
  fadiga?: number | null;
  horas_sono?: number | null;
  energia?: number | null;
  nota_opcional?: string | null;
  pulado?: boolean;
};

export type CheckinDiarioOut = {
  humor: number | null;
  estresse: number | null;
  qualidade_sono: number | null;
  fadiga: number | null;
  horas_sono: number | null;
  energia: number | null;
  nota_opcional: string | null;
  pulado: boolean;
  checkin_id: string;
  data: string;
  sinais: SinaisCheckin;
  chamadas_llm: 0;
};

export type CheckinSessaoIn = {
  status: "concluido" | "parcial" | "pulado";
  minutos_reais?: number | null;
  concentracao?: number | null;
  qualidade_sessao?: number | null;
  nota_opcional?: string | null;
};

export type CheckinSessaoOut = {
  status: "concluido" | "parcial" | "pulado";
  minutos_reais: number | null;
  concentracao: number | null;
  qualidade_sessao: number | null;
  nota_opcional: string | null;
  bloco_ocorrencia_id: string;
  data: string;
  planejado_min: number;
  chamadas_llm: 0;
};

export type CheckinsOut = {
  diarios: Array<CheckinDiarioOut>;
  sessoes: Array<CheckinSessaoOut>;
};

export type CompromissosIn = {
  compromissos: Array<JanelaHTTP>;
  sem_compromissos_fixos: boolean;
};

export type CompromissosOut = {
  compromissos: Array<JanelaHTTP>;
  sem_compromissos_fixos: boolean;
};

export type ConectarCalendarPitIn = {
  estudante_sintetico?: string | null;
  client_id?: string | null;
  client_secret?: string | null;
  redirect_uri?: string | null;
};

export type ConexaoAgendaOut = {
  provedor_agenda: "nenhum" | "calendarpit" | "google_calendar";
};

export type ConfirmarExtracaoIn = {
  extracao_id: string;
  materiais: Array<MaterialOutInput>;
  janelas: Array<JanelaRevisadaIn>;
  aprovado: true;
};

export type ConfirmarPlanoIn = {
  client_request_id: string;
  revisao_entrada: number;
  digest_agenda: string;
  aprovacao_humana_explicita: true;
  sincronizar_agenda?: boolean;
  secao?: "semana_atual" | "proxima_semana";
};

export type ConfirmarPlanoOut = {
  confirmado: true;
  plano_id: string;
  versao_plano: number;
  idempotente: boolean;
  reivindicacao_escrita: ReivindicacaoEscrita;
};

export type ConsentimentoLGPDIn = {
  versao_termo: string;
  aceito: true;
};

export type ConsentimentoLLMIn = {
  consentido: boolean;
  versao_termo: string;
};

export type ConsentimentoLLMOut = {
  consentido: boolean;
  versao_termo: string;
  registrado_em: string;
};

export type CriarPreviaIn = {
  semana_inicio: string;
  meta_horas_semana?: number | null;
  excecoes_semana?: Array<JanelaHTTP>;
  duracao_bloco_min?: 15 | 30 | 45 | 60 | 75 | 90 | 105 | 120;
  motivo_duracao?: string | null;
  plano_base_id?: string | null;
  revisao_base?: number | null;
  checkin_id?: string | null;
};

export type CriarPreviaInOutput = {
  semana_inicio: string;
  meta_horas_semana: number | null;
  excecoes_semana: Array<JanelaHTTP>;
  duracao_bloco_min: 15 | 30 | 45 | 60 | 75 | 90 | 105 | 120;
  motivo_duracao: string | null;
  plano_base_id: string | null;
  revisao_base: number | null;
  checkin_id: string | null;
};

export type DocumentoEnviado = {
  id: string;
  estudante_id: string;
  tipo: "pdf" | "imagem" | "audio" | "docx" | "pptx" | "texto";
  nome_arquivo: string;
  paginas?: number | null;
  hash: string;
};

export type ErroAPI = {
  erro: ErroDetalhe;
};

export type ErroDetalhe = {
  codigo: string;
  mensagem: string;
  request_id: string;
  campo?: string | null;
  detalhes?: JsonValue;
};

export type Evidencia = {
  pagina?: number | null;
  regiao?: string | null;
  trecho: string;
};

export type ExportacaoDadosOut = {
  perfil: PerfilProntidaoOut;
  consentimento_lgpd: ConsentimentoLGPDIn;
  consentimentos_llm: Array<ConsentimentoLLMOut>;
  compromissos: CompromissosOut;
  materiais: Array<MaterialOut>;
  extracoes: Array<ExtracaoOut>;
  janelas_extraidas: Array<JanelaExtraida>;
  fontes_materiais: Array<FonteDetalheOut>;
  checkins: CheckinsOut;
  entradas_previas: Array<CriarPreviaInOutput>;
  previas: Array<PreviaPlanoOut>;
  planos: Array<PlanoConfirmadoOut>;
  entradas_turnos: Array<TurnoInOutput>;
  turnos: Array<TurnoRespostaOut | TurnoPrecisaEntradaOut | TurnoPropostaOut | TurnoRecusaOut>;
};

export type ExtracaoConfirmadaOut = {
  materiais: Array<MaterialOut>;
  janelas: Array<JanelaExtraida>;
};

export type ExtracaoFormulario = {
  arquivo: Blob;
  pedido?: string | null;
};

export type ExtracaoOut = {
  extracao_id: string;
  documento: DocumentoEnviado;
  materiais: Array<MaterialExtraido>;
  janelas: Array<JanelaExtraida>;
  avisos: Array<string>;
  requer_confirmacao: true;
};

export type FonteDetalheOut = {
  fonte_id: string;
  tipo: "artigo" | "card" | "material_pagina";
  titulo: string;
  pagina: number | null;
  trecho: string;
  limites: Array<string>;
  evitar_uso_indevido: string | null;
  fronteira_nao_medica: string | null;
};

export type GoogleCodigoOut = {
  codigo: string;
};

export type GoogleIniciarOut = {
  url_autorizacao: string;
};

export type HorarioSono = {
  inicio: string;
  fim: string;
};

export type HorariosRefeicoes = {
  cafe: string;
  almoco: string;
  jantar: string;
};

export type HorariosRefeicoesInput = {
  cafe: string;
  almoco: string;
  jantar: string;
};

export type Janela = {
  dia: string;
  inicio: string;
  fim: string;
};

export type JanelaExtraida = {
  janela: Janela;
  tipo: "ocupado" | "prazo";
  descricao?: string;
  evidencia: Evidencia;
  confianca: number;
};

export type JanelaHTTP = {
  dia: string;
  inicio: string;
  fim: string;
};

export type JanelaRevisadaIn = {
  indice: number;
  janela: JanelaHTTP;
  tipo: "ocupado" | "prazo";
  descricao?: string;
};

export type JsonValue = null | boolean | number | string | JsonValue[] | { [chave: string]: JsonValue };

export type LoginIn = {
  email: string;
  senha: string;
};

export type MaterialCriacaoIn = {
  disciplina: string;
  titulo: string;
  carga: "alta" | "baixa";
  horas_estimadas: number;
  dificuldade: number;
  prazo?: string | null;
  id?: string | null;
};

export type MaterialExtraido = {
  id: string;
  disciplina: string;
  titulo: string;
  carga: "alta" | "baixa";
  horas_estimadas: number;
  dificuldade: number;
  prazo?: string | null;
  evidencias: Partial<Record<"id" | "disciplina" | "titulo" | "carga" | "horas_estimadas" | "dificuldade" | "prazo", Evidencia>>;
  confianca: number;
  requer_confirmacao?: boolean;
};

export type MaterialIn = {
  disciplina: string;
  titulo: string;
  carga: "alta" | "baixa";
  horas_estimadas: number;
  dificuldade: number;
  prazo?: string | null;
};

export type MaterialOut = {
  disciplina: string;
  titulo: string;
  carga: "alta" | "baixa";
  horas_estimadas: number;
  dificuldade: number;
  prazo: string | null;
  id: string;
};

export type MaterialOutInput = {
  disciplina: string;
  titulo: string;
  carga: "alta" | "baixa";
  horas_estimadas: number;
  dificuldade: number;
  prazo?: string | null;
  id: string;
};

export type MensagemFinal = {
  markdown: string;
  tom: string;
  links?: Array<string>;
};

export type PendenciaProntidao = {
  codigo: string;
  mensagem: string;
  escopo: "conta" | "semana" | "dia";
  destino: "rota" | "cartao";
};

export type PerfilIn = {
  cronotipo: "matutino" | "vespertino" | "noturno";
  sono: HorarioSono;
  refeicoes: HorariosRefeicoesInput;
  fuso_horario?: string;
};

export type PerfilInOutput = {
  cronotipo: "matutino" | "vespertino" | "noturno";
  sono: HorarioSono;
  refeicoes: HorariosRefeicoes;
  fuso_horario: string;
};

export type PerfilProntidaoOut = {
  estudante_id: string;
  nome: string;
  email: string;
  perfil: PerfilInOutput | null;
  cronotipo: "matutino" | "vespertino" | "noturno" | null;
  sono: HorarioSono | null;
  refeicoes: HorariosRefeicoes | null;
  pendencias: Array<PendenciaProntidao>;
  consentimento_llm: boolean;
  agenda_conectada: boolean;
  provedor_agenda: "nenhum" | "calendarpit" | "google_calendar";
  consentimento_lgpd_pendente: boolean;
};

export type PlanoConfirmadoOut = {
  plano_id: string;
  versao_plano: number;
  secao: "semana_atual" | "proxima_semana";
  proposta: PropostaPlano;
  validacao: ValidacaoPlano;
  mensagem: MensagemFinal;
  reivindicacao_escrita: ReivindicacaoEscrita;
};

export type PrazoCalendario = {
  data: string;
  titulo: string;
  material_id: string | null;
};

export type PreviaPlanoOut = {
  previa_id: string;
  revisao_entrada: number;
  digest_agenda: string;
  proposta: PropostaPlano;
  validacao: ValidacaoPlano;
  mensagem: MensagemFinal;
  requer_aprovacao_humana: true;
};

export type PropostaPlano = {
  estudante_id: string;
  semana_inicio: string;
  modo: "normal" | "reducao_danos";
  blocos: Array<BlocoPlano>;
  fora_da_grade: Array<string>;
  iteracao: number;
  deficit_min: Record<string, number>;
};

export type RastroTurno = {
  acao: "mensagem" | "responder_entrada" | "pedir_tatica" | "recalcular";
  tier_autorizado: 0 | 1 | 2;
  tier_executado: 0;
  chamadas_llm: 0;
};

export type ReferenciaFonte = {
  fonte_id: string;
  tipo: "artigo" | "card" | "material_pagina";
  titulo: string;
  pagina: number | null;
};

export type ReivindicacaoEscrita = {
  claim_id: string;
  provedor: "somente_app" | "calendarpit" | "google_calendar";
  status: "nao_solicitada" | "sincronizado" | "conflito_versao" | "falha_parcial" | "erro";
  acoes_aprovadas: Array<AcaoEscrita>;
  etag_verificado: boolean;
};

export type SessaoOut = {
  token: string;
  tipo: "Bearer";
  estudante_id: string;
  consentimento_lgpd_pendente: boolean;
};

export type SinaisCheckin = {
  energia_baixa: boolean;
  estresse_alto: boolean;
  sono_insuficiente: boolean;
  humor_baixo: boolean;
  qualidade_sono_baixa: boolean;
  fadiga_alta: boolean;
};

export type TurnoIn = {
  conversa_id?: string | null;
  client_turn_id: string;
  acao: "mensagem" | "responder_entrada" | "pedir_tatica" | "recalcular";
  texto?: string | null;
  respostas_entrada?: Record<string, JsonValue> | null;
  tier_autorizado?: 0 | 1 | 2;
  bloco_ocorrencia_id?: string | null;
  semana_inicio?: string | null;
};

export type TurnoInOutput = {
  conversa_id: string | null;
  client_turn_id: string;
  acao: "mensagem" | "responder_entrada" | "pedir_tatica" | "recalcular";
  texto: string | null;
  respostas_entrada: Record<string, JsonValue> | null;
  tier_autorizado: 0 | 1 | 2;
  bloco_ocorrencia_id: string | null;
  semana_inicio: string | null;
};

export type TurnoPrecisaEntradaOut = {
  turno_id: string;
  conversa_id: string;
  rastro: RastroTurno;
  fontes: Array<ReferenciaFonte>;
  veredito: Veredito | null;
  tipo: "precisa_entrada";
  pendencias: Array<PendenciaProntidao>;
};

export type TurnoPropostaOut = {
  turno_id: string;
  conversa_id: string;
  rastro: RastroTurno;
  fontes: Array<ReferenciaFonte>;
  veredito: Veredito | null;
  tipo: "proposta";
  previa: PreviaPlanoOut;
};

export type TurnoRecusaOut = {
  turno_id: string;
  conversa_id: string;
  rastro: RastroTurno;
  fontes: Array<ReferenciaFonte>;
  veredito: Veredito;
  tipo: "recusa";
};

export type TurnoRespostaOut = {
  turno_id: string;
  conversa_id: string;
  rastro: RastroTurno;
  fontes: Array<ReferenciaFonte>;
  veredito: Veredito | null;
  tipo: "resposta";
  mensagem: MensagemFinal;
};

export type ValidacaoPlano = {
  status: "APROVADO" | "REPROVADO";
  violacoes: Array<Violacao>;
  avisos: Array<AvisoValidacao>;
};

export type Veredito = {
  permitido: boolean;
  categoria?: "OK" | "PROMPT_INJECTION" | "HATE_SPEECH" | "MEDICAL_ADVICE" | "OUT_OF_SCOPE";
  resposta_bloqueio?: string | null;
};

export type Violacao = {
  regra: "CONFLITO_AGENDA" | "INTEGRIDADE_CIRCADIANA" | "SOBRECARGA";
  dia: string;
  bloco_id?: string | null;
  mensagem: string;
  excesso_min?: number | null;
};

export type TurnoOut = TurnoRespostaOut | TurnoPrecisaEntradaOut | TurnoPropostaOut | TurnoRecusaOut;
