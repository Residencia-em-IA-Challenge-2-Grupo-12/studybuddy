/** Contratos TypeScript da extração multimodal ([6.1]), espelhando `api/app/modules/agentes/contratos.py`. */

export type CargaCognitiva = "alta" | "baixa";
export type TipoDocumento = "pdf" | "imagem" | "audio" | "docx" | "pptx" | "texto";
export type TipoJanelaExtraida = "ocupado" | "prazo";
export type CampoMaterial =
  | "id"
  | "disciplina"
  | "titulo"
  | "carga"
  | "horas_estimadas"
  | "dificuldade"
  | "prazo";

export interface Janela {
  dia: string; // YYYY-MM-DD
  inicio: string; // HH:MM ou HH:MM:SS
  fim: string; // HH:MM ou HH:MM:SS
}

export interface Material {
  id: string;
  disciplina: string;
  titulo: string;
  carga: CargaCognitiva;
  horas_estimadas: number;
  dificuldade: number;
  prazo: string | null;
}

export interface DocumentoEnviado {
  id: string;
  estudante_id: string;
  tipo: TipoDocumento;
  nome_arquivo: string;
  paginas: number | null;
  hash: string;
}

export interface Evidencia {
  pagina: number | null;
  regiao: string | null;
  trecho: string;
}

export interface MaterialExtraido extends Material {
  evidencias: Partial<Record<CampoMaterial, Evidencia>>;
  confianca: number;
  requer_confirmacao: boolean;
}

export interface JanelaExtraida {
  janela: Janela;
  tipo: TipoJanelaExtraida;
  descricao: string;
  evidencia: Evidencia;
  confianca: number;
}

export interface ResultadoExtracao {
  extracao_id?: string;
  documento: DocumentoEnviado;
  materiais: MaterialExtraido[];
  janelas: JanelaExtraida[];
  avisos: string[];
}

export type StatusRevisao = "pendente" | "aceito" | "descartado";

export interface ItemRevisaoMaterial {
  status: StatusRevisao;
  editado: boolean;
  dados: MaterialExtraido;
}

export interface ItemRevisaoJanela {
  status: StatusRevisao;
  editado: boolean;
  dados: JanelaExtraida;
}

export interface AcervoConfirmado {
  materiais: Material[];
  janelas: JanelaExtraida[];
  documentos: DocumentoEnviado[];
}

export interface ConfirmacaoExtracaoResposta {
  documento_id: string;
  materiais_salvos: number;
  prazos_salvos: number;
  compromissos_salvos: number;
  colecao_vetorial: string;
  trechos_indexados: number;
  tempo_processamento_s: number;
  materiais: Material[];
  janelas: JanelaExtraida[];
}
