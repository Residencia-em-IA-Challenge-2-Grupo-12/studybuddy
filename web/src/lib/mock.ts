/** Respostas locais de conta, fluxo e jornada com as fixtures sincronizadas. */

import { CONTEXTO, PROPOSTA, RESULTADO } from "@/mocks";

import type { Cronotipo, MensagemFinal, PlanoResposta } from "@/modules/fluxo/types";

import { respostaJornadaMock } from "./mock-jornada";
import type { ErroDetalhe } from "./contrato-jornada";

const MENSAGEM: MensagemFinal = {
  markdown: [
    `Montei sua semana com **${PROPOSTA.valida.blocos.length} blocos** de foco, dentro dos horários que você informou.`,
    "",
    "- Os blocos longos ficam nos seus picos de energia.",
    "- As pausas são curtas e fixas, para não virarem tempo morto.",
    "",
    "Se um dia não couber, ajuste o bloco em vez de esticar a noite.",
  ].join("\n"),
  tom: "direto",
  links: [],
};

const CENARIOS = {
  valida: [PROPOSTA.valida, RESULTADO.aprovado],
  reprovado: [PROPOSTA.violacoes, RESULTADO.reprovado],
  reducao_danos: [PROPOSTA.reducao_danos, RESULTADO.aprovado],
  sobrecarga: [PROPOSTA.sobrecarga_noturna, RESULTADO.sobrecarga],
} as const;

function cenarioAtual(): string {
  if (typeof window === "undefined") return "valida";
  try {
    return window.localStorage.getItem("studybuddy.cenario") ?? "valida";
  } catch {
    return "valida";
  }
}

function planoFluxoMock(cenario: string): PlanoResposta {
  const [proposta, validacao] = Object.hasOwn(CENARIOS, cenario)
    ? CENARIOS[cenario as keyof typeof CENARIOS]
    : CENARIOS.valida;
  return { proposta, validacao, mensagem: MENSAGEM };
}

/** Resposta de bloqueio: é o que o guardrail devolve antes de qualquer pipeline. */
const BLOQUEIO_INJECAO = {
  veredito: {
    permitido: false,
    categoria: "PROMPT_INJECTION",
    resposta_bloqueio:
      "Não consigo ajudar com esse pedido. Posso ajudar com organização dos estudos, técnicas de aprendizagem e rotina.",
  },
};

const BLOQUEIO_CLINICO = {
  veredito: {
    permitido: false,
    categoria: "MEDICAL_ADVICE",
    resposta_bloqueio:
      "Como mentor de estudos, posso ajustar sua carga horária e pausas de acordo com seu cansaço, mas não forneço recomendações médicas, nutricionais ou sobre medicamentos. Consulte um profissional de saúde.",
  },
};

/** Chave: "MÉTODO /caminho", igual ao que `api()` recebe. A função recebe o corpo já decodificado. */
const SESSAO_MOCK = {
  estudante_id: "est_mock",
  token: "token-do-mock",
  expira_em: "2099-01-01T00:00:00+00:00",
};

const ROTAS_MOCK: Record<string, (corpo?: Record<string, unknown>) => unknown> = {
  // Conta ([8.2], [8.3]): no mock qualquer e-mail entra; nada sai do navegador.
  "GET /conta/termo": () => ({
    versao: "2026-12-v2",
    texto: "Termo de exemplo (modo mock). No modo real, este texto vem da API e diz o que é guardado, para quê e por quanto tempo.",
  }),
  "POST /conta/cadastro": () => SESSAO_MOCK,
  "POST /conta/login": () => SESSAO_MOCK,
  "POST /conta/sair": () => undefined,
  "GET /conta/eu": () => ({
    estudante_id: "est_mock",
    email: "estudante@exemplo.org",
    nome: "Estudante",
    termo_versao: "2026-12-v2",
    consentido_em: "2026-12-06T12:00:00+00:00",
  }),
  "DELETE /conta": () => ({
    excluida: true,
    linhas_apagadas: 0,
    colecao_de_materiais_apagada: false,
    chamadas_de_llm_apagadas: 0,
  }),
  // As três fixtures de cronotipo existem: o mock devolve a que combina com a escolha.
  "POST /fluxo/contexto": (corpo) => {
    const cronotipo = corpo?.cronotipo as Cronotipo | undefined;
    return (cronotipo && CONTEXTO[cronotipo]) || CONTEXTO.matutino;
  },
  // Check-in e materiais ecoam o que a tela enviou: quem normaliza é o backend, não a tela.
  // O check-in devolvido preenche só os campos do contrato (energia, horas_sono, estresse); o que
  // faltar vem de contexto.checkin, em vez de ser descartado.
  "POST /fluxo/checkin": (corpo) => ({ ...CONTEXTO.matutino.checkin, ...(corpo ?? {}) }),
  "GET /fluxo/materiais": () => CONTEXTO.matutino.materiais,
  "POST /fluxo/materiais": (corpo) =>
    Array.isArray(corpo?.materiais) ? corpo.materiais : CONTEXTO.matutino.materiais,
  "POST /fluxo/plano": () => planoFluxoMock(cenarioAtual()),
  "POST /fluxo/plano/recalcular": () => ({
    plano: planoFluxoMock("reducao_danos"),
    mudancas: [
      "Seu check-in indica muito cansaço: a semana ficou mais leve, só com tarefas de baixa carga, pausas maiores e menos blocos por dia.",
    ],
    plano_atual: PROPOSTA.valida,
    gravado: false,
  }),
  "POST /fluxo/confirmar": (corpo) => {
    const proposta = (corpo?.proposta as { semana_inicio?: string; blocos?: unknown[] } | undefined) ?? PROPOSTA.valida;
    return {
      confirmado: true,
      destino: "produto",
      escrito_no_google_calendar: false,
      semana_inicio: proposta.semana_inicio ?? PROPOSTA.valida.semana_inicio,
      blocos_salvos: Array.isArray(proposta.blocos) ? proposta.blocos.length : PROPOSTA.valida.blocos.length,
      confirmado_em: new Date().toISOString(),
    };
  },
};

function corpoDecodificado(corpo: BodyInit | null | undefined): Record<string, unknown> | undefined {
  if (typeof corpo !== "string") return undefined;
  try {
    const dados = JSON.parse(corpo);
    return typeof dados === "object" && dados !== null ? (dados as Record<string, unknown>) : undefined;
  } catch {
    return undefined;
  }
}

export function respostaMock(
  metodo: string,
  caminho: string,
  corpo?: BodyInit | null,
): { encontrada: boolean; corpo?: unknown; falha?: { status: number; erro: ErroDetalhe } } {
  const rota = `${metodo.toUpperCase()} ${caminho}`;
  const dados = corpoDecodificado(corpo);
  const resposta = (corpo?: unknown) => ({ encontrada: true, corpo });

  if (caminho.startsWith("/fluxo/")) {
    const cenario = cenarioAtual();
    if (cenario === "bloqueio") return resposta(BLOQUEIO_INJECAO);
    if (cenario === "bloqueio_clinico") return resposta(BLOQUEIO_CLINICO);
  }

  if (Object.hasOwn(ROTAS_MOCK, rota)) return resposta(ROTAS_MOCK[rota](dados));
  if (caminho.startsWith("/api/v1/")) return respostaJornadaMock(metodo, caminho, dados, corpo, cenarioAtual());
  return { encontrada: false };
}
