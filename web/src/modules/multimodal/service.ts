/** Serviço de extração multimodal: alterna entre mocks do ExtratorFake ([6.1]) e API real via env. */

import calendarioProvasFixture from "./mocks/calendario_provas.json";
import cronogramaPdfFixture from "./mocks/cronograma_pdf.json";
import ementaPdfFixture from "./mocks/ementa_pdf.json";
import fotoDegradadaFixture from "./mocks/foto_degradada.json";
import quadroHorariosFixture from "./mocks/quadro_horarios.json";
import type { Material, MaterialExtraido, ResultadoExtracao } from "./types";

export type ModoApi = "mock" | "real";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export function modoApiAtual(): ModoApi {
  return process.env.NEXT_PUBLIC_API_MODE === "real" ? "real" : "mock";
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

export async function extrairDocumento(
  file: File,
  tipoDetectado: "pdf" | "imagem",
  pedido?: string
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

  const res = await fetch(`${API_URL}/multimodal/extrair`, {
    method: "POST",
    body: form,
    cache: "no-store",
  });
  if (!res.ok) {
    let detalhe = `Erro HTTP ${res.status}`;
    try {
      const corpo = (await res.json()) as { detail?: string };
      if (corpo.detail) detalhe = corpo.detail;
    } catch {
      // mantém mensagem HTTP padrão
    }
    throw new Error(detalhe);
  }
  return (await res.json()) as ResultadoExtracao;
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
