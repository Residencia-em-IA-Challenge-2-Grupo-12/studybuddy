export type Termo = { versao: string; texto: string };

export type Conta = {
  estudante_id: string;
  email: string;
  nome: string;
  termo_versao: string;
  consentido_em: string;
};

export type Exclusao = {
  excluida: boolean;
  linhas_apagadas: number;
  colecao_de_materiais_apagada: boolean;
  chamadas_de_llm_apagadas: number;
};
