import calendarioProvasFixture from "./mocks/calendario_provas.json";
import cronogramaPdfFixture from "./mocks/cronograma_pdf.json";
import ementaPdfFixture from "./mocks/ementa_pdf.json";
import fotoDegradadaFixture from "./mocks/foto_degradada.json";
import quadroHorariosFixture from "./mocks/quadro_horarios.json";
import type { ResultadoExtracao } from "./types";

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

export function escolherMockPorArquivo(file: File, tipoDetectado: "pdf" | "imagem"): ResultadoExtracao {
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
