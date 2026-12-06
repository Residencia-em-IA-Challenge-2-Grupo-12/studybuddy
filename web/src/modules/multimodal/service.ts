/** Serviço de extração multimodal: alterna entre mocks do ExtratorFake ([6.1]) e API real via env. */

import calendarioProvasFixture from "./mocks/calendario_provas.json";
import cronogramaPdfFixture from "./mocks/cronograma_pdf.json";
import ementaPdfFixture from "./mocks/ementa_pdf.json";
import fotoDegradadaFixture from "./mocks/foto_degradada.json";
import quadroHorariosFixture from "./mocks/quadro_horarios.json";
import { api } from "@/lib/api";
import type { ConfirmarExtracaoIn, ExtracaoConfirmadaOut, ExtracaoOut } from "@/lib/contrato-jornada";
import { corpoJson } from "@/modules/fluxo/service";
import { MODO } from "@/lib/modo";
import type { JanelaExtraida, Material, MaterialExtraido, ResultadoExtracao } from "./types";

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

  const extracao = await api<ExtracaoOut>("/api/v1/materiais/extracoes", { method: "POST", body: form });
  return {
    ...extracao,
    documento: { ...extracao.documento, paginas: extracao.documento.paginas ?? null },
    materiais: extracao.materiais.map((m) => ({
      ...m,
      prazo: m.prazo ?? null,
      requer_confirmacao: m.requer_confirmacao ?? true,
      evidencias: Object.fromEntries(Object.entries(m.evidencias).map(([campo, evidencia]) => [
        campo, { ...evidencia, pagina: evidencia.pagina ?? null, regiao: evidencia.regiao ?? null },
      ])),
    })),
    janelas: extracao.janelas.map(normalizarJanela),
  };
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

function normalizarJanela(item: ExtracaoOut["janelas"][number]): JanelaExtraida {
  const { evidencia } = item;
  return {
    ...item,
    descricao: item.descricao ?? "",
    evidencia: { ...evidencia, pagina: evidencia.pagina ?? null, regiao: evidencia.regiao ?? null },
  };
}

export async function confirmarExtracao(
  resultado: ResultadoExtracao,
  materiais: Material[],
  janelas: { indice: number; dados: JanelaExtraida }[],
): Promise<{ materiais: Material[]; janelas: JanelaExtraida[] }> {
  if (MODO === "mock") return { materiais, janelas: janelas.map((j) => j.dados) };
  const entrada: ConfirmarExtracaoIn = {
    extracao_id: resultado.extracao_id ?? resultado.documento.id,
    aprovado: true,
    materiais,
    janelas: janelas.map(({ indice, dados: { janela, tipo, descricao } }) => ({ indice, janela, tipo, descricao })),
  };
  const confirmado = await api<ExtracaoConfirmadaOut>("/api/v1/materiais/confirmar", corpoJson(entrada));
  return { materiais: confirmado.materiais, janelas: confirmado.janelas.map(normalizarJanela) };
}

export async function removerMaterialDoAcervo(id: string) {
  if (MODO === "real") await api<void>(`/api/v1/materiais/${id}`, { method: "DELETE" });
}
