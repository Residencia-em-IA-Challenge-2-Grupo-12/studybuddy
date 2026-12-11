/** Transporte mock: responde por caminho, com os dados das fixtures da [0.2].
 *
 *  Os caminhos seguem o contrato das rotas `/fluxo/*` da API (OpenAPI em `/docs`); o mock é só um
 *  cenário de desenvolvimento, sem backend. */

import { CONTEXTO, PROPOSTA, RESULTADO } from "@/mocks";

import type { Cronotipo, MensagemFinal, PlanoResposta } from "@/modules/fluxo/types";

/** A [0.2] não tem fixture de `MensagemFinal`, então este texto é **sintético**: escrito aqui, no
 *  mock, para a tela do plano ter o que renderizar. Quando a fixture existir, o mock devolve a dela. */
export const MENSAGEM_SINTETICA: MensagemFinal = {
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

/** Cenários de plano. As fixtures da [0.2] **não emparelham por nome**: `resultado/sobrecarga.json`
 *  aponta para 2026-12-02, que só existe em `proposta/sobrecarga_noturna.json`. O pareamento abaixo é
 *  por coerência de datas, não por nome de arquivo.
 *  A escolha vem de `localStorage["studybuddy.cenario"]` (padrão `valida`), para os testes e para
 *  conferir os estados sem um seletor na tela. */
const CENARIOS: Record<string, () => PlanoResposta> = {
  valida: () => ({ proposta: PROPOSTA.valida, validacao: RESULTADO.aprovado, mensagem: MENSAGEM_SINTETICA }),
  reprovado: () => ({ proposta: PROPOSTA.violacoes, validacao: RESULTADO.reprovado, mensagem: MENSAGEM_SINTETICA }),
  reducao_danos: () => ({
    proposta: PROPOSTA.reducao_danos,
    validacao: RESULTADO.aprovado,
    mensagem: MENSAGEM_SINTETICA,
  }),
  sobrecarga: () => ({
    proposta: PROPOSTA.sobrecarga_noturna,
    validacao: RESULTADO.sobrecarga,
    mensagem: MENSAGEM_SINTETICA,
  }),
};

function cenarioAtual(): string {
  if (typeof window === "undefined") return "valida";
  try {
    return window.localStorage.getItem("studybuddy.cenario") ?? "valida";
  } catch {
    return "valida";
  }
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

let contaMock = {
  estudante_id: SESSAO_MOCK.estudante_id,
  email: "estudante@exemplo.org",
  nome: "Estudante",
  termo_versao: "2026-12-v1",
  consentido_em: "2026-12-06T12:00:00+00:00",
  tem_senha: true,
  lgpd_pendente: false,
  consentimento_ativo: true,
  consentimento_revogado_em: null as string | null,
};

let agendaEscritaMock: {
  escrita_conectada: boolean;
  provedor_escrita: "nenhum" | "google_calendar" | "calendarpit";
  calendarpit_disponivel: boolean;
  calendar_id: string;
} = {
  escrita_conectada: false,
  provedor_escrita: "nenhum",
  calendarpit_disponivel: true,
  calendar_id: "",
};

function atualizarContaMock(corpo?: Record<string, unknown>) {
  contaMock = {
    ...contaMock,
    email: typeof corpo?.email === "string" && corpo.email.trim() ? corpo.email.trim().toLowerCase() : contaMock.email,
    nome: typeof corpo?.nome === "string" ? corpo.nome.trim() : contaMock.nome,
  };
  return contaMock;
}

export const ROTAS_MOCK: Record<string, (corpo?: Record<string, unknown>) => unknown> = {
  "GET /health": () => ({ status: "mock", ollama: "mock", indice: { existe: true } }),
  // Conta ([8.2], [8.3]): no mock qualquer e-mail entra; nada sai do navegador.
  "GET /conta/termo": () => ({
    versao: "2026-12-v1",
    texto: "Termo de exemplo (modo mock). No modo real, este texto vem da API e diz o que é guardado, para quê e por quanto tempo.",
  }),
  "GET /conta/google/iniciar": () => ({ url_autorizacao: null }),
  "POST /conta/cadastro": () => SESSAO_MOCK,
  "POST /conta/login": () => SESSAO_MOCK,
  "POST /conta/sair": () => ({}),
  "GET /conta/eu": () => contaMock,
  "PUT /conta/eu": (corpo) => atualizarContaMock(corpo),
  "PATCH /conta/eu": (corpo) => atualizarContaMock(corpo),
  "POST /conta/consentimento/revogar": () => {
    contaMock = { ...contaMock, consentimento_ativo: false, consentimento_revogado_em: new Date().toISOString() };
    return contaMock;
  },
  "POST /conta/consentimento/aceitar": () => {
    contaMock = { ...contaMock, consentimento_ativo: true, consentimento_revogado_em: null, consentido_em: new Date().toISOString() };
    return contaMock;
  },
  "GET /conta/exportacao": () => ({
    conta: contaMock,
    perfil: ROTAS_MOCK["GET /fluxo/perfil"](),
    materiais: ROTAS_MOCK["GET /fluxo/materiais"](),
    compromissos: ROTAS_MOCK["GET /fluxo/compromissos"](),
    metas: ROTAS_MOCK["GET /fluxo/metas"](),
    checkins: [],
    historico_estudo: ROTAS_MOCK["GET /fluxo/historico"](),
    planos_confirmados: [ROTAS_MOCK["GET /fluxo/plano/confirmado"]()],
    agenda: {
      leitura_conectada: false,
      escrita_conectada: agendaEscritaMock.escrita_conectada,
      provedor_escrita: agendaEscritaMock.provedor_escrita,
    },
  }),
  "DELETE /conta": () => ({
    excluida: true,
    linhas_apagadas: 0,
    colecao_de_materiais_apagada: false,
    chamadas_de_llm_apagadas: 0,
  }),
  "GET /fluxo/plano/confirmado": () => ({
    estudante_id: "est_mock",
    semana_inicio: PROPOSTA.valida.semana_inicio,
    proposta: PROPOSTA.valida,
    confirmado_em: new Date().toISOString(),
  }),
  "GET /fluxo/historico": () => [],
  "POST /fluxo/sessoes/concluir": (corpo) => ({
    id: typeof corpo?.id === "string" ? corpo.id : `hist_${Date.now()}`,
    estudante_id: "est_mock",
    material_id: typeof corpo?.material_id === "string" ? corpo.material_id : "mat_mock",
    dia: typeof corpo?.dia === "string" ? corpo.dia : new Date().toISOString().slice(0, 10),
    minutos_estudados: typeof corpo?.minutos_estudados === "number" ? corpo.minutos_estudados : 50,
    planejado_min: typeof corpo?.planejado_min === "number" ? corpo.planejado_min : 50,
    bloco_ocorrencia_id: typeof corpo?.bloco_ocorrencia_id === "string" ? corpo.bloco_ocorrencia_id : null,
    tecnica: typeof corpo?.tecnica === "string" ? corpo.tecnica : "",
    concluido: corpo?.concluido !== false,
  }),
  "GET /fluxo/materiais": () => CONTEXTO.matutino.materiais,
  "POST /fluxo/materiais/itens": (corpo) => ({
    id: `mat_${Date.now()}`,
    disciplina: typeof corpo?.disciplina === "string" ? corpo.disciplina : "Geral",
    titulo: typeof corpo?.titulo === "string" ? corpo.titulo : "Material",
    carga: corpo?.carga === "alta" ? "alta" : "baixa",
    horas_estimadas: typeof corpo?.horas_estimadas === "number" ? corpo.horas_estimadas : 2,
    dificuldade: typeof corpo?.dificuldade === "number" ? corpo.dificuldade : 3,
    prazo: typeof corpo?.prazo === "string" ? corpo.prazo : null,
  }),
  "GET /multimodal/documentos": () => ["doc_mock_ementa"],
  "GET /multimodal/documentos/metadados": () => [
    {
      documento_id: "doc_mock_ementa",
      nome_arquivo: "ementa_calculo.pdf",
      tipo: "pdf",
      sha256: "mock-sha256",
      criado_em: new Date().toISOString(),
      trechos_indexados: 4,
      materiais_vinculados: ["mat_calc"],
    },
  ],
  "GET /fluxo/compromissos": () => [
    {
      id: "comp_aula",
      titulo: "Aula de Cálculo I",
      dias_semana: [0, 2, 4],
      inicio: "08:00:00",
      fim: "10:00:00",
    },
    {
      id: "comp_estagio",
      titulo: "Estágio",
      dias_semana: [0, 1, 2, 3, 4],
      inicio: "13:00:00",
      fim: "17:00:00",
    },
  ],
  "POST /fluxo/compromissos": (corpo) => ({
    id: `comp_${Date.now()}`,
    titulo: typeof corpo?.titulo === "string" ? corpo.titulo : "Compromisso",
    dias_semana: Array.isArray(corpo?.dias_semana) ? corpo.dias_semana : [0],
    inicio: typeof corpo?.inicio === "string" ? corpo.inicio : "09:00",
    fim: typeof corpo?.fim === "string" ? corpo.fim : "10:00",
  }),
  "GET /assistente/info": () => ({
    pipeline: "agentes",
    llm: "qwen3:8b",
    triagem: "qwen3:8b",
    embedding: "bge-m3",
    top_k: 5,
    porteiro_tau: 0.72,
  }),
  "POST /assistente/perguntar": (corpo) => ({
    pipeline: corpo?.pipeline === "classico" ? "classico" : "agentes",
    pergunta: typeof corpo?.pergunta === "string" ? corpo.pergunta : "Como revisar melhor?",
    resposta:
      "Alternar recuperação ativa com revisões espaçadas melhora a retenção de longo prazo sem aumentar o tempo total de estudo [Fonte: artigo_mock_01].",
    fontes: ["artigo_mock_01"],
    referencias: [
      {
        fonte: "artigo_mock_01",
        titulo: "Improving Students' Learning With Effective Learning Techniques",
        autores: "Dunlosky et al.",
        ano: 2013,
        revista: "Psychological Science in the Public Interest",
        doi: "10.1177/1529100612453266",
        url: "https://doi.org/10.1177/1529100612453266",
        licenca: "CC-BY",
        trecho: "Practice testing and distributed practice consistently show high utility across diverse learners and tasks.",
      },
    ],
    origem_fonte: "base_artigos",
    d1: 0.34,
    barrada_pelo_porteiro: false,
    sem_evidencia: false,
    chamadas_llm: 1,
    diagnostico: null,
    verificacao: { recusa: false, citadas: ["artigo_mock_01"], fora_do_contexto: [] },
    veredito: { permitido: true, categoria: "OK", motivos: [], resposta_bloqueio: null },
    latencia_s: 0.42,
    rastro: [],
  }),
  "GET /fluxo/bem-estar/resumo": () => ({
    semana_inicio: "2026-12-07",
    semana_fim: "2026-12-13",
    sono_medio_h: 7.3,
    delta_sono_medio_h: 0.4,
    noites_abaixo_meta: 1,
    delta_noites_abaixo_meta: -1,
    meta_sono_h: 8,
    energia_media: 3.8,
    delta_energia_media: 0.3,
    estresse_medio: 2.5,
    delta_estresse_medio: -0.5,
    sessoes_concluidas: 6,
    delta_sessoes_concluidas: 2,
    sessoes_planejadas: 8,
    total_checkins: 4,
    dias: [
      { dia: "2026-12-07", dia_semana: "seg", horas_sono: 7.5, energia: 4, estresse: 2, humor: 4, qualidade_sono: 4, fadiga: 2, indice_capacidade: 0.8, sessoes_concluidas: 2, minutos_estudados: 100 },
      { dia: "2026-12-08", dia_semana: "ter", horas_sono: 6.5, energia: 3, estresse: 3, humor: 3, qualidade_sono: 3, fadiga: 3, indice_capacidade: 0.62, sessoes_concluidas: 1, minutos_estudados: 50 },
      { dia: "2026-12-09", dia_semana: "qua", horas_sono: 8.0, energia: 4, estresse: 2, humor: 4, qualidade_sono: 4, fadiga: 2, indice_capacidade: 0.85, sessoes_concluidas: 2, minutos_estudados: 110 },
      { dia: "2026-12-10", dia_semana: "qui", horas_sono: 7.2, energia: 4, estresse: 3, humor: 4, qualidade_sono: 4, fadiga: 2, indice_capacidade: 0.75, sessoes_concluidas: 1, minutos_estudados: 50 },
      { dia: "2026-12-11", dia_semana: "sex", horas_sono: null, energia: null, estresse: null, humor: null, qualidade_sono: null, fadiga: null, indice_capacidade: null, sessoes_concluidas: 0, minutos_estudados: 0 },
      { dia: "2026-12-12", dia_semana: "sab", horas_sono: null, energia: null, estresse: null, humor: null, qualidade_sono: null, fadiga: null, indice_capacidade: null, sessoes_concluidas: 0, minutos_estudados: 0 },
      { dia: "2026-12-13", dia_semana: "dom", horas_sono: null, energia: null, estresse: null, humor: null, qualidade_sono: null, fadiga: null, indice_capacidade: null, sessoes_concluidas: 0, minutos_estudados: 0 },
    ],
    leitura: {
      resumo: "Você registrou 4 check-ins nesta semana, com sono médio de 7,3 h e 6 de 8 sessões concluídas.",
      funcionou: ["Sono mais regular elevou sua energia média para 3,8/5.", "6 sessões concluídas mantiveram o ritmo da semana."],
      pesou: ["1 noite ficou abaixo da sua meta habitual de 8,0 h."],
      ajustar: ["Proteja a janela de sono nos dias de maior carga cognitiva."],
    },
  }),
  "GET /fluxo/metas": () => [
    {
      id: "meta_calc",
      estudante_id: "est_mock",
      titulo: "Cálculo I",
      horas_semanais_meta: 4,
      prazo_final: null,
      prioridade: 4,
      concluida: false,
    },
  ],
  "POST /fluxo/metas": (corpo) => ({
    id: `meta_${Date.now()}`,
    estudante_id: "est_mock",
    titulo: typeof corpo?.titulo === "string" ? corpo.titulo : "Disciplina",
    horas_semanais_meta: typeof corpo?.horas_semanais_meta === "number" ? corpo.horas_semanais_meta : 2,
    prazo_final: typeof corpo?.prazo_final === "string" ? corpo.prazo_final : null,
    prioridade: typeof corpo?.prioridade === "number" ? corpo.prioridade : 3,
    concluida: Boolean(corpo?.concluida),
  }),
  "GET /fluxo/prazos/hoje": () => [],
  "GET /fluxo/prazos/proximos": () => {
    const hoje = new Date();
    const somarDias = (d: number) => {
      const alvo = new Date(hoje.getTime() + d * 86400000);
      return alvo.toISOString().slice(0, 10);
    };
    return [
      {
        id: "mat_calc",
        origem: "material",
        titulo: "Lista de Integrais",
        disciplina: "Cálculo I",
        prazo: somarDias(2),
        dias_restantes: 2,
        dificuldade: 4,
        carga: "alta",
        horas_estimadas: 3,
      },
      {
        id: "mat_ed",
        origem: "material",
        titulo: "Árvores Binárias",
        disciplina: "Estruturas de Dados",
        prazo: somarDias(5),
        dias_restantes: 5,
        dificuldade: 3,
        carga: "alta",
        horas_estimadas: 2.5,
      },
    ];
  },
  "GET /fluxo/checkin/ultimo": () => ({
    estudante_id: "est_mock",
    data_referencia: new Date().toISOString().slice(0, 10),
    checkin: CONTEXTO.matutino.checkin,
    indice_capacidade: CONTEXTO.matutino.indice_capacidade,
    humor: 4,
    qualidade_sono: 4,
    fadiga: 2,
  }),
  "POST /multimodal/checkin-audio": () => ({
    transcricao: "Dormi sete horas e meia, minha energia está em quatro e o estresse em dois.",
    energia: 4,
    estresse: 2,
    horas_sono: 7.5,
    campos_faltantes: [],
    evidencias: {},
    requer_confirmacao: true,
    avisos: [],
    veredito: { permitido: true, categoria: "OK", motivos: [], resposta_bloqueio: null },
  }),
  "POST /multimodal/transcrever": () => ({
    transcricao: "Monte meu plano semanal priorizando a prova de sexta-feira.",
    veredito: { permitido: true, categoria: "OK", motivos: [], resposta_bloqueio: null },
  }),
  "GET /fluxo/perfil": () => ({
    estudante_id: "est_mock",
    nome: "Estudante",
    cronotipo: "matutino",
    sono: { inicio: "22:00", fim: "06:00" },
    refeicoes: { cafe: "07:00", almoco: "12:00", jantar: "19:00", duracao_min: 60, incluir_cafe: false },
    expediente_inicio: "07:00",
    expediente_fim: "18:00",
    agenda_conectada: false,
  }),
  "PUT /fluxo/perfil": (corpo) => ({
    estudante_id: "est_mock",
    nome: typeof corpo?.nome === "string" && corpo.nome.trim() ? corpo.nome.trim() : "Estudante",
    cronotipo: (corpo?.cronotipo as Cronotipo | undefined) ?? "matutino",
    sono: (corpo?.sono as { inicio: string; fim: string } | undefined) ?? { inicio: "22:00", fim: "06:00" },
    refeicoes: (corpo?.refeicoes as Record<string, unknown> | undefined) ?? {
      cafe: "07:00",
      almoco: "12:00",
      jantar: "19:00",
      duracao_min: 60,
      incluir_cafe: false,
    },
    expediente_inicio: typeof corpo?.expediente_inicio === "string" ? corpo.expediente_inicio : "07:00",
    expediente_fim: typeof corpo?.expediente_fim === "string" ? corpo.expediente_fim : "18:00",
    agenda_conectada: Boolean(corpo?.agendaConectada ?? corpo?.agenda_conectada),
  }),
  "GET /fluxo/agenda/status": () => ({
    conectada: false,
    modo: "somente_leitura",
    escopo: "https://www.googleapis.com/auth/calendar.readonly",
    calendar_id: "primary",
    origem: "nenhuma",
  }),
  "GET /fluxo/agenda/oauth-url": () => ({
    url: null,
    escopo: "https://www.googleapis.com/auth/calendar.readonly",
    configurado: false,
  }),
  "DELETE /fluxo/agenda": () => ({}),
  "GET /fluxo/agenda/escrita/status": () => ({ ...agendaEscritaMock }),
  "GET /fluxo/agenda/escrita/oauth-url": () => ({
    url: null,
    escopo: "https://www.googleapis.com/auth/calendar.events",
    configurado: false,
  }),
  "POST /fluxo/agenda/calendarpit/conectar": (corpo) => {
    const usuario =
      typeof corpo?.estudante_sintetico === "string" && corpo.estudante_sintetico.trim()
        ? corpo.estudante_sintetico.trim()
        : "est_mock";
    agendaEscritaMock = {
      escrita_conectada: true,
      provedor_escrita: "calendarpit",
      calendarpit_disponivel: true,
      calendar_id: `${usuario}-calendar`,
    };
    return { ...agendaEscritaMock };
  },
  "DELETE /fluxo/agenda/escrita": () => {
    agendaEscritaMock = {
      escrita_conectada: false,
      provedor_escrita: "nenhum",
      calendarpit_disponivel: true,
      calendar_id: "",
    };
    return {};
  },
  // As três fixtures de cronotipo existem: o mock devolve a que combina com a escolha.
  "POST /fluxo/contexto": (corpo) => {
    const cronotipo = corpo?.cronotipo as Cronotipo | undefined;
    return (cronotipo && CONTEXTO[cronotipo]) || CONTEXTO.matutino;
  },
  // Check-in e materiais ecoam o que a tela enviou: quem normaliza é o backend, não a tela.
  // O check-in devolvido preenche só os campos do contrato (energia, horas_sono, estresse); o que
  // faltar vem de contexto.checkin, em vez de ser descartado.
  "POST /fluxo/checkin": (corpo) => ({
    ...CONTEXTO.matutino.checkin,
    ...(corpo ?? {}),
    indice_capacidade: CONTEXTO.matutino.indice_capacidade,
    data_referencia: new Date().toISOString().slice(0, 10),
    humor: typeof corpo?.humor === "number" ? corpo.humor : null,
    qualidade_sono: typeof corpo?.qualidade_sono === "number" ? corpo.qualidade_sono : null,
    fadiga: typeof corpo?.fadiga === "number" ? corpo.fadiga : null,
  }),
  "POST /fluxo/materiais": (corpo) =>
    Array.isArray(corpo?.materiais) ? corpo.materiais : CONTEXTO.matutino.materiais,
  "POST /fluxo/plano": () => ({
    ...(CENARIOS[cenarioAtual()] ?? CENARIOS.valida)(),
    previa_agenda_id: agendaEscritaMock.escrita_conectada ? "previa_mock_1" : null,
    digest_agenda: agendaEscritaMock.escrita_conectada ? "0".repeat(64) : null,
  }),
  "POST /fluxo/plano/recalcular": () => ({
    plano: {
      ...CENARIOS.reducao_danos(),
      previa_agenda_id: agendaEscritaMock.escrita_conectada ? "previa_mock_recalc" : null,
      digest_agenda: agendaEscritaMock.escrita_conectada ? "0".repeat(64) : null,
    },
    mudancas: [
      "Seu check-in indica muito cansaço: a semana ficou mais leve, só com tarefas de baixa carga, pausas maiores e menos blocos por dia.",
    ],
    plano_atual: PROPOSTA.valida,
    mudou: true,
    gravado: false,
  }),
  "POST /fluxo/confirmar": (corpo) => {
    const proposta = (corpo?.proposta as { semana_inicio?: string; blocos?: unknown[] } | undefined) ?? PROPOSTA.valida;
    const blocosSalvos = Array.isArray(proposta.blocos) ? proposta.blocos.length : PROPOSTA.valida.blocos.length;
    const sincronizar = Boolean(corpo?.sincronizar_agenda && corpo?.aprovacao_humana_explicita);
    const sincronizado = sincronizar && agendaEscritaMock.escrita_conectada;
    return {
      confirmado: true,
      destino: sincronizado ? "produto_e_agenda" : "produto",
      escrito_no_google_calendar: sincronizado && agendaEscritaMock.provedor_escrita === "google_calendar",
      semana_inicio: proposta.semana_inicio ?? PROPOSTA.valida.semana_inicio,
      blocos_salvos: blocosSalvos,
      confirmado_em: new Date().toISOString(),
      sincronizacao_status: sincronizado ? "sincronizado" : sincronizar ? "conflito_versao" : "nao_solicitada",
      sincronizacao_provedor: sincronizado ? agendaEscritaMock.provedor_escrita : "nenhum",
      sincronizacao_claim_id: sincronizado ? "claim_mock_1" : null,
      sincronizacao_etag_verificado: sincronizado,
      sincronizacao_mensagem: sincronizado
        ? "Plano sincronizado com a agenda."
        : sincronizar
          ? "Nenhuma agenda conectada para sincronização."
          : null,
      acoes_aprovadas: sincronizado ? blocosSalvos : 0,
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
): { encontrada: boolean; corpo?: unknown } {
  // Cenário de bloqueio: todo passo do fluxo responde como o guardrail responderia.
  if (caminho.startsWith("/fluxo/") || caminho.startsWith("/multimodal/checkin-audio") || caminho.startsWith("/multimodal/transcrever")) {
    const cenario = cenarioAtual();
    if (cenario === "bloqueio") return { encontrada: true, corpo: BLOQUEIO_INJECAO };
    if (cenario === "bloqueio_clinico") return { encontrada: true, corpo: BLOQUEIO_CLINICO };
  }

  const metodoUpper = metodo.toUpperCase();
  const caminhoBase = caminho.split("?")[0];
  const rota = ROTAS_MOCK[`${metodoUpper} ${caminhoBase}`];
  if (rota) return { encontrada: true, corpo: rota(corpoDecodificado(corpo)) };

  const dados = corpoDecodificado(corpo);
  if (metodoUpper === "PUT" && caminhoBase.startsWith("/fluxo/materiais/")) {
    const id = decodeURIComponent(caminhoBase.slice("/fluxo/materiais/".length));
    return { encontrada: true, corpo: { id, ...(dados ?? {}) } };
  }
  if (metodoUpper === "DELETE" && (caminhoBase.startsWith("/fluxo/materiais/") || caminhoBase.startsWith("/multimodal/documentos/") || caminhoBase.startsWith("/fluxo/compromissos/"))) {
    return { encontrada: true, corpo: undefined };
  }
  if (metodoUpper === "PUT" && caminhoBase.startsWith("/fluxo/compromissos/")) {
    const id = decodeURIComponent(caminhoBase.slice("/fluxo/compromissos/".length));
    return { encontrada: true, corpo: { id, ...(dados ?? {}) } };
  }
  if (metodoUpper === "PUT" && caminhoBase.startsWith("/fluxo/metas/")) {
    const id = decodeURIComponent(caminhoBase.slice("/fluxo/metas/".length));
    return { encontrada: true, corpo: { id, estudante_id: "est_mock", ...(dados ?? {}) } };
  }
  if (metodoUpper === "DELETE" && caminhoBase.startsWith("/fluxo/metas/")) {
    return { encontrada: true, corpo: undefined };
  }

  return { encontrada: false };
}
