/** Serviço de extração multimodal: alterna entre mocks do ExtratorFake ([6.1]) e API real via env. */

import calendarioProvasFixture from "./mocks/calendario_provas.json";
import cronogramaPdfFixture from "./mocks/cronograma_pdf.json";
import ementaPdfFixture from "./mocks/ementa_pdf.json";
import fotoDegradadaFixture from "./mocks/foto_degradada.json";
import quadroHorariosFixture from "./mocks/quadro_horarios.json";
import { api, ApiError } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { exigirPermitido } from "@/lib/veredito";
import type {
  ConfirmacaoExtracaoResposta,
  DocumentoEnviado,
  JanelaExtraida,
  Material,
  MaterialExtraido,
  ResultadoExtracao,
} from "./types";

export type ModoApi = "mock" | "real";

export function modoApiAtual(): ModoApi {
  return MODO;
}

export interface FixtureExemplo {
  id: string;
  rotulo: string;
  descricao: string;
  tipo: "pdf" | "imagem";
  resultado: ResultadoExtracao;
}

function comoResultado(json: unknown): ResultadoExtracao {
  return json as ResultadoExtracao;
}

export const FIXTURES_MOCK: FixtureExemplo[] = [
  {
    id: "ementa_pdf",
    rotulo: "Ementa em PDF",
    descricao: "Cálculo II e Física I (2 págs., pág. 2 sem texto)",
    tipo: "pdf",
    resultado: comoResultado(ementaPdfFixture),
  },
  {
    id: "cronograma_pdf",
    rotulo: "Cronograma em PDF",
    descricao: "Programação Web, Banco de Dados II e Ética",
    tipo: "pdf",
    resultado: comoResultado(cronogramaPdfFixture),
  },
  {
    id: "quadro_horarios",
    rotulo: "Foto de quadro de horários",
    descricao: "Foto inclinada com aulas fixas e prova P2",
    tipo: "imagem",
    resultado: comoResultado(quadroHorariosFixture),
  },
  {
    id: "calendario_provas",
    rotulo: "Print de calendário de provas",
    descricao: "Algoritmos, Redes e Probabilidade",
    tipo: "imagem",
    resultado: comoResultado(calendarioProvasFixture),
  },
  {
    id: "foto_degradada",
    rotulo: "Foto degradada (teste de aviso)",
    descricao: "Foto escura/borrada — sem horários chutados",
    tipo: "imagem",
    resultado: comoResultado(fotoDegradadaFixture),
  },
];

function clonarResultado(res: ResultadoExtracao): ResultadoExtracao {
  return JSON.parse(JSON.stringify(res)) as ResultadoExtracao;
}

function escolherMockPorArquivo(file: File, tipoDetectado: "pdf" | "imagem"): ResultadoExtracao {
  const nome = file.name.toLowerCase();
  const porPalavra: unknown =
    (nome.includes("cronograma") && cronogramaPdfFixture) ||
    (nome.includes("ementa") && ementaPdfFixture) ||
    (nome.includes("degradad") && fotoDegradadaFixture) ||
    (nome.includes("calendario") && calendarioProvasFixture) ||
    (nome.includes("quadro") && quadroHorariosFixture) ||
    (tipoDetectado === "pdf" ? ementaPdfFixture : quadroHorariosFixture);

  const copia = clonarResultado(comoResultado(porPalavra));
  copia.documento = {
    ...copia.documento,
    nome_arquivo: file.name,
    tipo: tipoDetectado,
  };
  return copia;
}

export async function extrairPorFixtureMock(fixtureId: string): Promise<ResultadoExtracao> {
  const encontrada = FIXTURES_MOCK.find((f) => f.id === fixtureId);
  if (!encontrada) {
    throw new Error(`Fixture '${fixtureId}' não encontrada.`);
  }
  await new Promise((r) => setTimeout(r, 180));
  return clonarResultado(encontrada.resultado);
}

function ehRegistro(valor: unknown): valor is Record<string, unknown> {
  return typeof valor === "object" && valor !== null && !Array.isArray(valor);
}

function resultadoExtracaoValido(valor: unknown): valor is ResultadoExtracao {
  if (!ehRegistro(valor)) return false;
  const { documento, materiais, janelas, avisos } = valor;
  if (!ehRegistro(documento) || typeof documento.id !== "string" || typeof documento.nome_arquivo !== "string") {
    return false;
  }
  if (!Array.isArray(materiais) || !Array.isArray(janelas) || !Array.isArray(avisos)) return false;
  return (
    materiais.every(
      (m) =>
        ehRegistro(m) &&
        typeof m.id === "string" &&
        typeof m.disciplina === "string" &&
        typeof m.titulo === "string" &&
        typeof m.confianca === "number" &&
        ehRegistro(m.evidencias),
    ) &&
    janelas.every(
      (j) =>
        ehRegistro(j) &&
        ehRegistro(j.janela) &&
        typeof j.descricao === "string" &&
        ehRegistro(j.evidencia) &&
        typeof j.confianca === "number",
    )
  );
}

export async function extrairDocumento(
  file: File,
  tipoDetectado: "pdf" | "imagem",
  pedido?: string,
  signal?: AbortSignal,
): Promise<ResultadoExtracao> {
  if (modoApiAtual() === "mock") {
    await new Promise((r) => setTimeout(r, 250));
    return escolherMockPorArquivo(file, tipoDetectado);
  }

  const form = new FormData();
  form.append("arquivo", file);
  if (pedido && pedido.trim()) {
    form.append("pedido", pedido.trim());
  }

  const resposta = exigirPermitido(await api<unknown>("/multimodal/extrair", { method: "POST", body: form, signal }));
  if (!resultadoExtracaoValido(resposta)) {
    throw new ApiError(200, "A API retornou uma resposta inválida ou incompleta na extração. Tente novamente.", {
      codigo: "RESPOSTA_INVALIDA",
      categoria: "resposta_invalida",
      recuperavel: true,
    });
  }
  return resposta;
}

export async function confirmarExtracao(
  documento: DocumentoEnviado,
  materiais: Material[],
  janelas: JanelaExtraida[]
): Promise<ConfirmacaoExtracaoResposta> {
  if (modoApiAtual() === "mock") {
    return {
      documento_id: documento.id,
      materiais_salvos: materiais.length,
      prazos_salvos:
        materiais.filter((m) => Boolean(m.prazo)).length +
        janelas.filter((j) => j.tipo === "prazo").length,
      compromissos_salvos: janelas.filter((j) => j.tipo === "ocupado").length,
      colecao_vetorial: "mock",
      trechos_indexados: 0,
      tempo_processamento_s: 0,
      materiais,
    };
  }

  return api<ConfirmacaoExtracaoResposta>("/multimodal/confirmar", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ documento, materiais, janelas }),
  });
}

/** Converte `MaterialExtraido` confirmado em `Material` sem perder nenhum campo ([6.1]). */
export function confirmarParaMaterial(item: MaterialExtraido): Material {
  return {
    id: item.id,
    disciplina: item.disciplina.trim(),
    titulo: item.titulo.trim(),
    carga: item.carga,
    horas_estimadas: Number(item.horas_estimadas),
    dificuldade: Number(item.dificuldade),
    prazo: item.prazo && item.prazo.trim() ? item.prazo.trim() : null,
  };
}
