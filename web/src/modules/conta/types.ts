export type Termo = { versao: string; texto: string };

export type Conta = {
  estudante_id: string;
  email: string;
  nome: string;
  termo_versao: string;
  consentido_em: string;
  consentimento_ativo?: boolean;
  consentimento_revogado_em?: string | null;
};

export type AtualizarPerfilPayload = {
  nome?: string;
  email?: string;
  senha_atual?: string;
  nova_senha?: string;
};

export type PlanoConfirmadoResumo = {
  estudante_id?: string;
  semana_inicio: string;
  confirmado_em: string;
  proposta: {
    semana_inicio?: string;
    blocos: Array<{ id?: string; disciplina?: string; dia?: string }>;
  };
};

export type AgendaStatusResumo = {
  conectada: boolean;
  escopo: string;
  calendar_id: string;
  origem: string;
};

export type PreferenciasNotificacao = {
  lembreteCheckin: boolean;
  inicioBloco: boolean;
  revisaoSemanal: boolean;
};

export type Exclusao = {
  excluida: boolean;
  linhas_apagadas: number;
  colecao_de_materiais_apagada: boolean;
  chamadas_de_llm_apagadas: number;
};
