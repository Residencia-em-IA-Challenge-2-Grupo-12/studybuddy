/** Respostas locais da jornada com as fixtures sincronizadas. */

import { JORNADA, PROPOSTA, RESULTADO } from "@/mocks";

import type {
  CheckinDiarioIn, CheckinDiarioOut, ConfirmarPlanoIn, ConfirmarPlanoOut, MaterialOut, MensagemFinal,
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

function perfilMock(entrada: PerfilIn): PerfilProntidaoOut {
  const base = JORNADA.PerfilProntidaoOut as PerfilProntidaoOut;
  return { ...base, ...entrada, perfil: { fuso_horario: "America/Sao_Paulo", ...entrada } };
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
  if (!caminho.startsWith("/api/v1/")) return { encontrada: false };
  const rota = `${metodo.toUpperCase()} ${caminho}`;
  const dados: unknown = typeof corpo === "string" ? JSON.parse(corpo) : undefined;
  const resposta = (corpo?: unknown) => ({ encontrada: true, corpo });

  if (rota === "PUT /api/v1/eu/perfil") {
    materiais.clear();
    return resposta(perfilMock(dados as PerfilIn));
  }
  if (rota === "POST /api/v1/mentor/turnos") return resposta(turnoMock(dados as TurnoIn));
  if (rota === "POST /api/v1/planos/previas" || /^POST \/api\/v1\/planos\/[^/]+\/recalcular$/.test(rota)) {
    return resposta(previaMock());
  }
  if (/^POST \/api\/v1\/planos\/[^/]+\/confirmar$/.test(rota)) {
    return resposta(confirmarMock(dados as ConfirmarPlanoIn));
  }
  const diario = /^PUT \/api\/v1\/checkins\/diarios\/([^/]+)$/.exec(rota);
  if (diario) return resposta(checkinMock(diario[1], dados as CheckinDiarioIn));

  if (rota === "GET /api/v1/materiais") return resposta([...materiais.values()]);
  if (rota === "POST /api/v1/materiais") {
    const material = dados as MaterialOut;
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
    const atualizado = { ...(dados as MaterialOut), id };
    materiais.set(id, atualizado);
    return resposta(atualizado);
  }
  return { encontrada: false };
}
