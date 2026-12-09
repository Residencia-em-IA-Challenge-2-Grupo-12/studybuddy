/** Respostas locais de conta, fluxo e jornada com as fixtures sincronizadas. */

import { CONTEXTO, JORNADA, PROPOSTA, RESULTADO } from "@/mocks";

import type { Cronotipo, MensagemFinal, PlanoResposta } from "@/modules/fluxo/types";

import type {
  CheckinDiarioIn, CheckinDiarioOut, ConfirmarPlanoIn, ConfirmarPlanoOut, MaterialOut,
  PerfilIn, PerfilProntidaoOut, PreviaPlanoOut, TurnoIn, TurnoOut, TurnoRecusaOut,
} from "./contrato-jornada";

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

function perfilMock(entrada: PerfilIn): PerfilProntidaoOut {
  const base = JORNADA.PerfilProntidaoOut as PerfilProntidaoOut;
  return { ...base, ...entrada, estudante_id: SESSAO_MOCK.estudante_id, perfil: { fuso_horario: "America/Sao_Paulo", ...entrada } };
}

function checkinMock(data: string, entrada: CheckinDiarioIn): CheckinDiarioOut {
  const energia = entrada.energia ?? (entrada.fadiga == null ? null : 6 - entrada.fadiga);
  const ativo = !entrada.pulado;
  return {
    ...JORNADA.CheckinDiarioOut,
    humor: entrada.humor ?? null,
    estresse: entrada.estresse ?? null,
    qualidade_sono: entrada.qualidade_sono ?? null,
    fadiga: entrada.fadiga ?? null,
    horas_sono: entrada.horas_sono ?? null,
    nota_opcional: entrada.nota_opcional ?? null,
    pulado: !ativo,
    data,
    energia,
    chamadas_llm: 0,
    sinais: {
      energia_baixa: ativo && (energia === 1 || energia === 2),
      estresse_alto: ativo && (entrada.estresse ?? 0) >= 4,
      sono_insuficiente: ativo && entrada.horas_sono != null && entrada.horas_sono < 6,
      humor_baixo: ativo && (entrada.humor === 1 || entrada.humor === 2),
      qualidade_sono_baixa: ativo && (entrada.qualidade_sono === 1 || entrada.qualidade_sono === 2),
      fadiga_alta: ativo && (entrada.fadiga ?? 0) >= 4,
    },
  };
}

function previaMock(): PreviaPlanoOut {
  const cenario = cenarioAtual();
  const [proposta, validacao] = Object.hasOwn(CENARIOS, cenario)
    ? CENARIOS[cenario as keyof typeof CENARIOS]
    : CENARIOS.valida;
  return {
    previa_id: `mock_${Object.hasOwn(CENARIOS, cenario) ? cenario : "valida"}`,
    revisao_entrada: JORNADA.PreviaPlanoOut.revisao_entrada,
    digest_agenda: JORNADA.PreviaPlanoOut.digest_agenda,
    proposta: {
      ...proposta,
      blocos: proposta.blocos.map((bloco) => ({
        ...bloco,
        bloco_ocorrencia_id: `mock_${bloco.dia}_${bloco.inicio.replaceAll(":", "")}_${bloco.material_id}`,
        alinhamento: "preferido",
        motivo_escolha: bloco.justificativa ?? "Horário de exemplo.",
      })),
      deficit_min: {},
    },
    validacao: { ...validacao, avisos: [] },
    mensagem: MENSAGEM,
    requer_aprovacao_humana: true,
  };
}

const confirmacoes = new Map<string, ConfirmarPlanoOut>();

function confirmarMock(entrada: ConfirmarPlanoIn): ConfirmarPlanoOut {
  const anterior = confirmacoes.get(entrada.client_request_id);
  if (anterior) return { ...anterior, idempotente: true };

  const exemplo = JORNADA.ConfirmarPlanoOut as ConfirmarPlanoOut;
  const claim = exemplo.reivindicacao_escrita;
  const resposta: ConfirmarPlanoOut = {
    ...exemplo,
    reivindicacao_escrita: entrada.sincronizar_agenda ? {
      ...claim,
      acoes_aprovadas: previaMock().proposta.blocos.map((bloco) => ({
        event_id: `sb_${bloco.bloco_ocorrencia_id}`,
        bloco_ocorrencia_id: bloco.bloco_ocorrencia_id,
        etag_observado: null,
      })),
    } : { ...claim, provedor: "somente_app", status: "nao_solicitada", acoes_aprovadas: [], etag_verificado: false },
  };
  confirmacoes.set(entrada.client_request_id, resposta);
  return resposta;
}

function turnoMock(entrada: TurnoIn): TurnoOut {
  const cenario = cenarioAtual();
  const exemplo = JORNADA.TurnoRecusaOut as TurnoRecusaOut;
  const base = { ...exemplo, rastro: { ...exemplo.rastro, acao: entrada.acao } };
  if (cenario === "bloqueio") return base;
  if (cenario === "bloqueio_clinico") {
    return {
      ...base,
      veredito: {
        permitido: false,
        categoria: "MEDICAL_ADVICE",
        resposta_bloqueio:
          "Posso ajustar sua carga de estudo e suas pausas de acordo com seu cansaço. Para orientações de saúde, consulte um profissional.",
      },
    };
  }
  return { ...base, tipo: "resposta", veredito: null, mensagem: MENSAGEM };
}

const materiais = new Map<string, MaterialOut>();

export function respostaMock(
  metodo: string,
  caminho: string,
  corpo?: BodyInit | null,
): { encontrada: boolean; corpo?: unknown } {
  const rota = `${metodo.toUpperCase()} ${caminho}`;
  const dados = corpoDecodificado(corpo);
  const resposta = (corpo?: unknown) => ({ encontrada: true, corpo });

  if (caminho.startsWith("/fluxo/")) {
    const cenario = cenarioAtual();
    if (cenario === "bloqueio") return resposta(BLOQUEIO_INJECAO);
    if (cenario === "bloqueio_clinico") return resposta(BLOQUEIO_CLINICO);
  }

  if (Object.hasOwn(ROTAS_MOCK, rota)) return resposta(ROTAS_MOCK[rota](dados));
  if (rota === "POST /api/v1/auth/cadastro") return resposta({ estudante_id: SESSAO_MOCK.estudante_id });
  if (rota === "POST /api/v1/auth/login") return resposta({
    estudante_id: SESSAO_MOCK.estudante_id,
    token: SESSAO_MOCK.token,
    tipo: "Bearer",
    consentimento_lgpd_pendente: false,
  });
  if (rota === "DELETE /api/v1/auth/sessao") return resposta();
  if (rota === "GET /api/v1/eu") return resposta({ ...JORNADA.PerfilProntidaoOut, estudante_id: SESSAO_MOCK.estudante_id });
  if (rota === "PUT /api/v1/eu/perfil") {
    materiais.clear();
    return resposta(perfilMock(dados as unknown as PerfilIn));
  }
  if (rota === "POST /api/v1/mentor/turnos") return resposta(turnoMock(dados as unknown as TurnoIn));
  if (rota === "POST /api/v1/planos/previas" || /^POST \/api\/v1\/planos\/[^/]+\/recalcular$/.test(rota)) {
    return resposta(previaMock());
  }
  if (/^POST \/api\/v1\/planos\/[^/]+\/confirmar$/.test(rota)) {
    return resposta(confirmarMock(dados as unknown as ConfirmarPlanoIn));
  }
  const diario = /^PUT \/api\/v1\/checkins\/diarios\/([^/]+)$/.exec(rota);
  if (diario) return resposta(checkinMock(diario[1], dados as CheckinDiarioIn));

  if (rota === "GET /api/v1/materiais") return resposta([...materiais.values()]);
  if (rota === "POST /api/v1/materiais") {
    const material = dados as unknown as MaterialOut;
    materiais.set(material.id, material);
    return resposta(material);
  }
  const material = /^(PUT|DELETE) \/api\/v1\/materiais\/([^/]+)$/.exec(rota);
  if (material) {
    const [, metodoMaterial, id] = material;
    if (metodoMaterial === "DELETE") {
      materiais.delete(id);
      return resposta();
    }
    const atualizado = { ...(dados as unknown as MaterialOut), id };
    materiais.set(id, atualizado);
    return resposta(atualizado);
  }
  return { encontrada: false };
}
