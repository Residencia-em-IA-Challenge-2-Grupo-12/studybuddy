import { JORNADA, PROPOSTA, RESULTADO } from "@/mocks";
import { hoje, somarDias } from "@/modules/jornada/datas";
import { escolherMockPorArquivo } from "@/modules/multimodal/fixtures";

import type {
  CadastroIn, CalendarioIntervaloOut, CheckinDiarioIn, CheckinDiarioOut, CheckinSessaoIn, CheckinSessaoOut,
  CheckinsOut, CompromissosOut, ConfirmarExtracaoIn, ConfirmarPlanoIn, ConfirmarPlanoOut, ConsentimentoLGPDIn,
  ConsentimentoLLMOut, CriarPreviaInOutput, ErroDetalhe, ExportacaoDadosOut, ExtracaoConfirmadaOut, ExtracaoOut,
  FonteDetalheOut, JanelaExtraida, MaterialCriacaoIn, MaterialOut, PerfilInOutput, PerfilProntidaoOut,
  PlanoConfirmadoOut, PreviaPlanoOut, SessaoOut, TurnoIn, TurnoInOutput, TurnoOut, TurnoRecusaOut,
} from "./contrato-jornada";
import { obterSessao } from "./sessao";

const CENARIOS = {
  valida: [PROPOSTA.valida, RESULTADO.aprovado],
  reprovado: [PROPOSTA.violacoes, RESULTADO.reprovado],
  reducao_danos: [PROPOSTA.reducao_danos, RESULTADO.aprovado],
  sobrecarga: [PROPOSTA.sobrecarga_noturna, RESULTADO.sobrecarga],
} as const;

const BASE_PERFIL: PerfilProntidaoOut = JORNADA.PerfilProntidaoOut as PerfilProntidaoOut;
const TERMO: ConsentimentoLGPDIn = { aceito: true, versao_termo: "2026-12-v2" };
const FONTE: FonteDetalheOut = {
  fonte_id: "card_recuperacao_ativa", tipo: "card", titulo: "Recuperação ativa", pagina: null,
  trecho: "Feche seu material e tente lembrar as ideias principais. Em seguida, confira o que faltou e pratique novamente.",
  limites: ["Orientação geral para estudo."], evitar_uso_indevido: null, fronteira_nao_medica: null,
};
let sequencia = 0;
const id = (prefixo: string) => `mock_${prefixo}_${++sequencia}`;

function estudante(id: string, nome = "Estudante", email = "estudante@example.org", lgpd = TERMO) {
  return {
    id, nome, email, lgpd, pendente: false, perfil: null as PerfilInOutput | null, revisao: 0,
    provedor: "nenhum" as PerfilProntidaoOut["provedor_agenda"],
    compromissos: { compromissos: [], sem_compromissos_fixos: false } as CompromissosOut,
    consentimentos: [] as ConsentimentoLLMOut[],
    materiais: new Map<string, MaterialOut>(),
    extracoes: new Map<string, ExtracaoOut>(),
    janelasExtraidas: new Map<string, JanelaExtraida>(),
    fontes: new Map<string, { materialId: string; detalhe: FonteDetalheOut }>(),
    diarios: new Map<string, CheckinDiarioOut>(),
    sessoes: new Map<string, CheckinSessaoOut>(),
    ocorrencias: new Map<string, PreviaPlanoOut["proposta"]["blocos"][number]>(),
    previas: new Map<string, { entrada: CriarPreviaInOutput; previa: PreviaPlanoOut }>(),
    planos: new Map<string, PlanoConfirmadoOut>(),
    confirmacoes: new Map<string, { previaId: string; entrada: ConfirmarPlanoIn; resultado: ConfirmarPlanoOut }>(),
    turnos: new Map<string, { entrada: TurnoInOutput; resultado: TurnoOut }>(),
  };
}

type Estudante = ReturnType<typeof estudante>;
const estudantes = new Map<string, Estudante>();
const contasPorEmail = new Map<string, string>();
const codigosGoogle = new Set<string>();

function sessaoDe(conta: Estudante): SessaoOut {
  return { token: id("sessao"), tipo: "Bearer", estudante_id: conta.id, consentimento_lgpd_pendente: conta.pendente };
}

function prontidao(conta: Estudante): PerfilProntidaoOut {
  const { perfil } = conta;
  const pendencias = BASE_PERFIL.pendencias.filter(({ codigo }) => (
    (codigo === "PERFIL" && !perfil) ||
    (codigo === "CONSENTIMENTO_LLM" && conta.consentimentos.length === 0) ||
    (codigo === "COMPROMISSOS" && !conta.compromissos.sem_compromissos_fixos && !conta.compromissos.compromissos.length)
  ));
  if (!conta.materiais.size) pendencias.push({
    codigo: "MATERIAIS", mensagem: "Adicione materiais de estudo.", escopo: "semana", destino: "rota",
  });
  if (!conta.diarios.has(hoje(perfil?.fuso_horario))) pendencias.push({
    codigo: "CHECKIN_DIARIO", mensagem: "Registre o check-in de hoje.", escopo: "dia", destino: "cartao",
  });
  return {
    estudante_id: conta.id, nome: conta.nome, email: conta.email, perfil,
    cronotipo: perfil?.cronotipo ?? null, sono: perfil?.sono ?? null, refeicoes: perfil?.refeicoes ?? null,
    pendencias, consentimento_llm: conta.consentimentos.at(-1)?.consentido ?? false,
    agenda_conectada: conta.provedor !== "nenhum", provedor_agenda: conta.provedor,
    consentimento_lgpd_pendente: conta.pendente,
  };
}

function checkinMock(conta: Estudante, data: string, entrada: CheckinDiarioIn): CheckinDiarioOut {
  const energia = entrada.energia ?? (entrada.fadiga == null ? null : 6 - entrada.fadiga);
  const ativo = !entrada.pulado;
  const registro: CheckinDiarioOut = {
    ...JORNADA.CheckinDiarioOut,
    checkin_id: `mock_dia_${data}`,
    humor: entrada.humor ?? null,
    estresse: entrada.estresse ?? null,
    qualidade_sono: entrada.qualidade_sono ?? null,
    fadiga: entrada.fadiga ?? null,
    horas_sono: entrada.horas_sono ?? null,
    nota_opcional: entrada.nota_opcional ?? null,
    pulado: !ativo, data, energia, chamadas_llm: 0,
    sinais: {
      energia_baixa: ativo && (energia === 1 || energia === 2),
      estresse_alto: ativo && (entrada.estresse ?? 0) >= 4,
      sono_insuficiente: ativo && entrada.horas_sono != null && entrada.horas_sono < 6,
      humor_baixo: ativo && (entrada.humor === 1 || entrada.humor === 2),
      qualidade_sono_baixa: ativo && (entrada.qualidade_sono === 1 || entrada.qualidade_sono === 2),
      fadiga_alta: ativo && (entrada.fadiga ?? 0) >= 4,
    },
  };
  if (JSON.stringify(conta.diarios.get(data)) !== JSON.stringify(registro)) conta.revisao++;
  conta.diarios.set(data, registro);
  return registro;
}

function criarPrevia(conta: Estudante, semana: string, cenario: string, iteracao = 0): PreviaPlanoOut {
  const [proposta, validacao] = Object.hasOwn(CENARIOS, cenario) ? CENARIOS[cenario as keyof typeof CENARIOS] : CENARIOS.valida;
  const deslocamento = Math.round((Date.parse(semana) - Date.parse(proposta.semana_inicio)) / 86_400_000);
  const blocos = proposta.blocos.map((bloco) => ({
    ...bloco,
    dia: somarDias(bloco.dia, deslocamento),
    bloco_ocorrencia_id: `mock_${semana}_${bloco.id}`,
    fontes: [FONTE.fonte_id],
    alinhamento: "preferido" as const,
    motivo_escolha: bloco.justificativa ?? "Horário de exemplo.",
  }));
  const previa: PreviaPlanoOut = {
    previa_id: id("previa"),
    revisao_entrada: conta.revisao,
    digest_agenda: JORNADA.PreviaPlanoOut.digest_agenda,
    proposta: { ...proposta, estudante_id: conta.id, semana_inicio: semana, blocos, deficit_min: {}, iteracao },
    validacao: {
      ...validacao, avisos: [],
      violacoes: validacao.violacoes.map((item) => ({ ...item, dia: somarDias(item.dia, deslocamento) })),
    },
    mensagem: { markdown: `A prévia de exemplo tem **${blocos.length} blocos**. Revise os horários antes de confirmar.`, tom: "direto" },
    requer_aprovacao_humana: true,
  };
  conta.previas.set(previa.previa_id, {
    entrada: {
      semana_inicio: semana, meta_horas_semana: null, excecoes_semana: [], duracao_bloco_min: 60,
      motivo_duracao: null, plano_base_id: null, revisao_base: null, checkin_id: null,
    },
    previa,
  });
  return previa;
}

const resposta = (corpo?: unknown) => ({ encontrada: true as const, corpo });
const falha = (status: number, codigo: string, mensagem: string) => ({
  encontrada: true as const,
  falha: { status, erro: { codigo, mensagem, request_id: "mock" } satisfies ErroDetalhe },
});
const ausente = (mensagem: string) => falha(404, "NAO_ENCONTRADO", mensagem);

function confirmarMock(conta: Estudante, previaId: string, entrada: ConfirmarPlanoIn) {
  const anterior = conta.confirmacoes.get(entrada.client_request_id);
  if (anterior) {
    if (anterior.previaId !== previaId || JSON.stringify(anterior.entrada) !== JSON.stringify(entrada)) {
      return falha(409, "CHAVE_IDEMPOTENCIA_REUTILIZADA", "A chave já foi usada em outra confirmação.");
    }
    return resposta({ ...anterior.resultado, idempotente: true });
  }
  const previa = conta.previas.get(previaId)?.previa;
  if (!previa) return ausente("Prévia não encontrada.");
  if (previa.revisao_entrada !== conta.revisao || entrada.revisao_entrada !== conta.revisao ||
    entrada.digest_agenda !== previa.digest_agenda) {
    return falha(409, "CONFLITO_VERSAO_AGENDA", "Os dados da prévia mudaram. Recalcule antes de confirmar.");
  }
  if (!entrada.aprovacao_humana_explicita || previa.validacao.status !== "APROVADO") {
    return falha(422, "PLANO_REPROVADO", "Revise a prévia antes de confirmar.");
  }

  const { proposta, validacao, mensagem } = previa;
  const planoAnterior = conta.planos.get(proposta.semana_inicio);
  const sincronizado = entrada.sincronizar_agenda && conta.provedor !== "nenhum";
  const resultado: ConfirmarPlanoOut = {
    confirmado: true, idempotente: false,
    plano_id: planoAnterior?.plano_id ?? id("plano"),
    versao_plano: (planoAnterior?.versao_plano ?? 0) + 1,
    reivindicacao_escrita: {
      claim_id: id("claim"),
      provedor: sincronizado ? "calendarpit" : "somente_app",
      status: sincronizado ? "sincronizado" : entrada.sincronizar_agenda ? "erro" : "nao_solicitada",
      acoes_aprovadas: sincronizado ? proposta.blocos.map((bloco) => ({
        event_id: `sb_${bloco.bloco_ocorrencia_id}`, bloco_ocorrencia_id: bloco.bloco_ocorrencia_id, etag_observado: null,
      })) : [],
      etag_verificado: Boolean(sincronizado),
    },
  };
  const { plano_id, versao_plano, reivindicacao_escrita } = resultado;
  conta.planos.set(proposta.semana_inicio, {
    plano_id, versao_plano, reivindicacao_escrita, proposta, validacao, mensagem, secao: entrada.secao ?? "semana_atual",
  });
  for (const bloco of proposta.blocos) conta.ocorrencias.set(bloco.bloco_ocorrencia_id, bloco);
  conta.confirmacoes.set(entrada.client_request_id, { previaId, entrada, resultado });
  return resposta(resultado);
}

function turnoMock(conta: Estudante, dados: TurnoIn, cenario: string): TurnoOut {
  const anterior = conta.turnos.get(dados.client_turn_id);
  if (anterior) return anterior.resultado;
  const entrada: TurnoInOutput = {
    client_turn_id: dados.client_turn_id, acao: dados.acao, conversa_id: dados.conversa_id ?? null, texto: dados.texto ?? null,
    respostas_entrada: dados.respostas_entrada ?? null, tier_autorizado: dados.tier_autorizado ?? 0,
    bloco_ocorrencia_id: dados.bloco_ocorrencia_id ?? null, semana_inicio: dados.semana_inicio ?? null,
  };
  const exemplo = JORNADA.TurnoRecusaOut as TurnoRecusaOut;
  const base = {
    turno_id: id("turno"), conversa_id: entrada.conversa_id ?? id("conversa"),
    rastro: { ...exemplo.rastro, acao: entrada.acao, tier_autorizado: entrada.tier_autorizado },
    fontes: [], veredito: null,
  };
  let resultado: TurnoOut;
  if (cenario === "bloqueio" || cenario === "bloqueio_clinico") {
    resultado = {
      ...base, tipo: "recusa", veredito: cenario === "bloqueio" ? exemplo.veredito : {
        permitido: false, categoria: "MEDICAL_ADVICE",
        resposta_bloqueio: "Posso ajudar a planejar estudos e pausas. Para orientações de saúde, consulte um profissional.",
      },
    };
  } else if (entrada.acao === "recalcular") {
    resultado = entrada.semana_inicio
      ? { ...base, tipo: "proposta", previa: criarPrevia(conta, entrada.semana_inicio, cenario) }
      : { ...base, tipo: "precisa_entrada", pendencias: [{
        codigo: "SEMANA_INICIO", mensagem: "Informe o primeiro dia da semana.", escopo: "semana", destino: "cartao",
      }] };
  } else if (entrada.acao === "mensagem" && !entrada.texto?.trim()) {
    resultado = { ...base, tipo: "precisa_entrada", pendencias: [{
      codigo: "TEXTO", mensagem: "Conte o que você quer estudar.", escopo: "dia", destino: "cartao",
    }] };
  } else {
    const bloco = entrada.bloco_ocorrencia_id ? conta.ocorrencias.get(entrada.bloco_ocorrencia_id) : undefined;
    const fontes = [FONTE, ...[...conta.fontes.values()].filter((f) => f.materialId === bloco?.material_id).map((f) => f.detalhe)]
      .map(({ fonte_id, tipo, titulo, pagina }) => ({ fonte_id, tipo, titulo, pagina }));
    resultado = {
      ...base, tipo: "resposta", fontes,
      mensagem: { markdown: FONTE.trecho, tom: "direto", links: fontes.map((f) => f.fonte_id) },
    };
  }
  conta.turnos.set(dados.client_turn_id, { entrada, resultado });
  return resultado;
}

function checkins(conta: Estudante, inclui: (dia: string) => boolean): CheckinsOut {
  return {
    diarios: [...conta.diarios.values()].filter((d) => inclui(d.data)),
    sessoes: [...conta.sessoes.values()].filter((s) => inclui(s.data)),
  };
}

function calendario(conta: Estudante, inclui: (dia: string) => boolean): CalendarioIntervaloOut {
  const janelas = [...conta.janelasExtraidas.values()];
  return {
    fuso_horario: conta.perfil?.fuso_horario ?? "America/Sao_Paulo",
    ocupados: [...conta.compromissos.compromissos, ...janelas.filter((j) => j.tipo === "ocupado").map((j) => j.janela)]
      .filter((j) => inclui(j.dia)),
    prazos: [
      ...[...conta.materiais.values()].flatMap((m) => m.prazo ? [{ data: m.prazo, titulo: m.titulo, material_id: m.id }] : []),
      ...janelas.filter((j) => j.tipo === "prazo").map((j) => ({ data: j.janela.dia, titulo: j.descricao ?? "Prazo", material_id: null })),
    ].filter((p) => inclui(p.data)).sort((a, b) => a.data.localeCompare(b.data)),
    blocos_confirmados: [...conta.planos.values()].flatMap((p) => p.proposta.blocos).filter((b) => inclui(b.dia)),
  };
}

function exportacao(conta: Estudante): ExportacaoDadosOut {
  return {
    perfil: prontidao(conta), consentimento_lgpd: conta.lgpd, consentimentos_llm: conta.consentimentos,
    compromissos: conta.compromissos, materiais: [...conta.materiais.values()], extracoes: [...conta.extracoes.values()],
    janelas_extraidas: [...conta.janelasExtraidas.values()], fontes_materiais: [...conta.fontes.values()].map((f) => f.detalhe),
    checkins: checkins(conta, () => true), entradas_previas: [...conta.previas.values()].map((p) => p.entrada),
    previas: [...conta.previas.values()].map((p) => p.previa), planos: [...conta.planos.values()],
    entradas_turnos: [...conta.turnos.values()].map((t) => t.entrada), turnos: [...conta.turnos.values()].map((t) => t.resultado),
  };
}

function materialMock(conta: Estudante, dados: MaterialCriacaoIn, materialId = dados.id ?? id("material")) {
  const material: MaterialOut = { ...dados, id: materialId, prazo: dados.prazo ?? null };
  conta.materiais.set(materialId, material);
  conta.revisao++;
  return resposta(material);
}

function confirmarExtracaoMock(conta: Estudante, entrada: ConfirmarExtracaoIn) {
  const extracao = conta.extracoes.get(entrada.extracao_id);
  if (!extracao) return ausente("Extração não encontrada.");
  const confirmacao: ExtracaoConfirmadaOut = { materiais: [], janelas: [] };
  for (const m of entrada.materiais) {
    const material = { ...m, prazo: m.prazo ?? null };
    conta.materiais.set(m.id, material);
    confirmacao.materiais.push(material);
    const evidencia = extracao.materiais.find(({ id }) => id === m.id)?.evidencias.titulo;
    if (evidencia) {
      const fonte = `material_pagina_${m.id}`;
      conta.fontes.set(fonte, { materialId: m.id, detalhe: {
        fonte_id: fonte, tipo: "material_pagina", titulo: material.titulo, pagina: evidencia.pagina ?? null,
        trecho: evidencia.trecho, limites: [], evitar_uso_indevido: null, fronteira_nao_medica: null,
      } });
    }
  }
  for (const { indice, janela, tipo, descricao } of entrada.janelas) {
    const exemplo = extracao.janelas[indice];
    if (!exemplo) continue;
    const item = { ...exemplo, janela, tipo, descricao };
    conta.janelasExtraidas.set(`${entrada.extracao_id}/${indice}`, item);
    confirmacao.janelas.push(item);
  }
  conta.revisao++;
  return resposta(confirmacao);
}

export function respostaJornadaMock(
  metodo: string, caminho: string, dados: Record<string, unknown> | undefined, corpo: BodyInit | null | undefined, cenario: string,
) {
  const { pathname, searchParams } = new URL(caminho, "http://studybuddy.mock");
  const rota = `${metodo.toUpperCase()} ${pathname.slice("/api/v1".length)}`;
  const estudanteId = obterSessao()?.estudante_id ?? "est_mock";
  const conta = estudantes.get(estudanteId) ?? estudante(estudanteId);
  estudantes.set(estudanteId, conta);
  const de = searchParams.get("de") ?? "";
  const ate = searchParams.get("ate") ?? "";
  const inclui = (dia: string) => de <= dia && dia <= ate;

  switch (rota) {
    case "POST /auth/cadastro": {
      const entrada = dados as unknown as CadastroIn;
      const email = entrada.email.toLowerCase();
      if (contasPorEmail.has(email)) return falha(409, "EMAIL_EM_USO", "Este e-mail já está cadastrado.");
      const titular = estudante(id("estudante"), entrada.nome, email, entrada.consentimento_lgpd);
      contasPorEmail.set(email, titular.id);
      estudantes.set(titular.id, titular);
      return resposta({ estudante_id: titular.id });
    }
    case "POST /auth/login": {
      const email = String(dados?.email).toLowerCase();
      const titularId = contasPorEmail.get(email) ?? (email === conta.email ? conta.id : id("estudante"));
      const titular = estudantes.get(titularId) ?? estudante(titularId, "Estudante", email);
      contasPorEmail.set(email, titular.id);
      estudantes.set(titular.id, titular);
      return resposta(sessaoDe(titular));
    }
    case "GET /auth/google/iniciar": {
      const codigo = id("google");
      codigosGoogle.add(codigo);
      return resposta({ url_autorizacao: `/auth/google/retorno#codigo=${codigo}` });
    }
    case "POST /auth/google/trocar": {
      if (!codigosGoogle.delete(String(dados?.codigo))) return falha(400, "GOOGLE_OAUTH", "Código de troca inválido ou expirado.");
      const titular = estudantes.get("est_google_mock") ?? { ...estudante("est_google_mock"), pendente: true };
      estudantes.set(titular.id, titular);
      return resposta(sessaoDe(titular));
    }
    case "POST /auth/lgpd/consentir":
      conta.lgpd = dados as unknown as ConsentimentoLGPDIn;
      conta.pendente = false;
      return resposta(prontidao(conta));
    case "DELETE /auth/sessao": return resposta();
    case "GET /eu": return resposta(prontidao(conta));
    case "PUT /eu/perfil":
      conta.perfil = { fuso_horario: "America/Sao_Paulo", ...dados } as PerfilInOutput;
      conta.revisao++;
      return resposta(prontidao(conta));
    case "PUT /eu/consentimentos/llm": {
      const registro = { ...dados, registrado_em: new Date().toISOString() } as ConsentimentoLLMOut;
      conta.consentimentos.push(registro);
      return resposta(registro);
    }
    case "GET /eu/exportacao": return resposta(exportacao(conta));
    case "DELETE /eu":
      estudantes.delete(conta.id);
      if (contasPorEmail.get(conta.email) === conta.id) contasPorEmail.delete(conta.email);
      return resposta();
    case "GET /eu/compromissos": return resposta(conta.compromissos);
    case "PUT /eu/compromissos":
      conta.compromissos = dados as unknown as CompromissosOut;
      conta.revisao++;
      return resposta(conta.compromissos);
    case "POST /agenda/calendarpit/conectar":
      conta.provedor = "calendarpit";
      conta.revisao++;
      return resposta({ provedor_agenda: conta.provedor });
    case "DELETE /agenda/conexao":
      conta.provedor = "nenhum";
      conta.revisao++;
      return resposta();
    case "GET /materiais": return resposta([...conta.materiais.values()]);
    case "POST /materiais": return materialMock(conta, dados as unknown as MaterialCriacaoIn);
    case "POST /materiais/extracoes": {
      const arquivo = corpo instanceof FormData ? corpo.get("arquivo") : null;
      if (!arquivo || typeof arquivo === "string") return falha(422, "ENTRADA_INVALIDA", "Escolha um arquivo.");
      const fixture = escolherMockPorArquivo(arquivo, arquivo.name.toLowerCase().endsWith(".pdf") ? "pdf" : "imagem");
      const extracaoId = id("extracao");
      const extracao: ExtracaoOut = {
        ...fixture, extracao_id: extracaoId, documento: { ...fixture.documento, id: id("documento"), estudante_id: conta.id },
        materiais: fixture.materiais.map((m) => ({ ...m, id: id("material") })), requer_confirmacao: true,
      };
      conta.extracoes.set(extracaoId, extracao);
      return resposta(extracao);
    }
    case "POST /materiais/confirmar": return confirmarExtracaoMock(conta, dados as unknown as ConfirmarExtracaoIn);
    case "GET /checkins": return resposta(checkins(conta, inclui));
    case "GET /calendario": return resposta(calendario(conta, inclui));
    case "POST /mentor/turnos": return resposta(turnoMock(conta, dados as unknown as TurnoIn, cenario));
    case "POST /planos/previas": return resposta(criarPrevia(conta, String(dados?.semana_inicio), cenario));
    case "GET /planos": {
      const plano = conta.planos.get(searchParams.get("semana") ?? "");
      return plano ? resposta(plano) : ausente("Plano confirmado não encontrado para esta semana.");
    }
  }

  const diario = /^PUT \/checkins\/diarios\/([^/]+)$/.exec(rota);
  if (diario) {
    const entrada = dados as CheckinDiarioIn;
    if (!entrada.pulado && [entrada.humor, entrada.estresse, entrada.qualidade_sono, entrada.fadiga].some((n) => n == null)) {
      return falha(422, "ENTRADA_INVALIDA", "Informe as quatro escalas ou marque o check-in como pulado.");
    }
    return resposta(checkinMock(conta, diario[1], entrada));
  }

  const sessao = /^PUT \/checkins\/sessoes\/([^/]+)$/.exec(rota);
  if (sessao) {
    const bloco = conta.ocorrencias.get(sessao[1]);
    if (!bloco) return ausente("Sessão planejada não encontrada.");
    const entrada = dados as unknown as CheckinSessaoIn;
    if (entrada.minutos_reais != null && (!Number.isInteger(entrada.minutos_reais) || entrada.minutos_reais < 0)) {
      return falha(422, "ENTRADA_INVALIDA", "Informe minutos a partir de zero.");
    }
    const registro: CheckinSessaoOut = {
      status: entrada.status, minutos_reais: entrada.minutos_reais ?? null, concentracao: entrada.concentracao ?? null,
      qualidade_sessao: entrada.qualidade_sessao ?? null, nota_opcional: entrada.nota_opcional ?? null,
      bloco_ocorrencia_id: sessao[1], data: bloco.dia, planejado_min: bloco.foco_min, chamadas_llm: 0,
    };
    conta.sessoes.set(sessao[1], registro);
    return resposta(registro);
  }

  const plano = /^POST \/planos\/([^/]+)\/(confirmar|recalcular)$/.exec(rota);
  if (plano) {
    if (plano[2] === "confirmar") return confirmarMock(conta, plano[1], dados as unknown as ConfirmarPlanoIn);
    const anterior = conta.previas.get(plano[1])?.previa;
    return anterior ? resposta(criarPrevia(conta, anterior.proposta.semana_inicio, cenario, anterior.proposta.iteracao + 1))
      : ausente("Prévia não encontrada.");
  }

  const fonte = /^GET \/fontes\/([^/]+)$/.exec(rota);
  if (fonte) {
    const detalhe = fonte[1] === FONTE.fonte_id ? FONTE : conta.fontes.get(decodeURIComponent(fonte[1]))?.detalhe;
    return detalhe ? resposta(detalhe) : ausente("Fonte não encontrada.");
  }

  const material = /^(PUT|DELETE) \/materiais\/([^/]+)$/.exec(rota);
  if (material) {
    const materialId = decodeURIComponent(material[2]);
    if (!conta.materiais.has(materialId)) return ausente("Material não encontrado.");
    if (material[1] === "PUT") return materialMock(conta, dados as unknown as MaterialCriacaoIn, materialId);
    conta.materiais.delete(materialId);
    for (const [fonteId, fonte] of conta.fontes) if (fonte.materialId === materialId) conta.fontes.delete(fonteId);
    conta.revisao++;
    return resposta();
  }
  return { encontrada: false as const };
}
