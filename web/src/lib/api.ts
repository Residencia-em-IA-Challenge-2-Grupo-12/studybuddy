import { urlEntrada } from "./destino";
import { respostaMock } from "./mock";
import { MODO } from "./modo";
import { limparSessao, obterSessao } from "./sessao";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

const TETO_MENSAGEM = 240;

export type CategoriaErroApi =
  | "cancelado"
  | "api_indisponivel"
  | "modelo_indisponivel"
  | "servico_externo"
  | "servico_indisponivel"
  | "tempo_limite"
  | "ocupado"
  | "nao_autenticado"
  | "sessao_expirada"
  | "permissao"
  | "nao_encontrado"
  | "conflito"
  | "validacao"
  | "resposta_invalida"
  | "erro_inesperado";

export type EstadoSaude = {
  status: "ok" | "degraded" | "mock";
  ollama: "ok" | "erro" | "indisponivel" | "mock";
  indice: { existe: boolean; trechos?: number; versao?: string };
};

type OpcoesErroApi = {
  codigo?: string;
  categoria?: CategoriaErroApi;
  requestId?: string | null;
  recuperavel?: boolean;
};

/** Erro padronizado da camada HTTP. Compatível com os formatos atuais do FastAPI
 *  (`{detail: string}`, `{detail: [{loc, msg}]}` e `text/plain`) e com o contrato
 *  global da #127 (`{codigo, mensagem, request_id}` + header `X-Request-ID`).
 *  Nunca expõe corpos brutos, stack traces, credenciais ou dados internos. */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly codigo: string;
  readonly categoria: CategoriaErroApi;
  readonly requestId: string | null;
  readonly recuperavel: boolean;

  constructor(status: number, detail: string, opcoes: OpcoesErroApi = {}) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.categoria = opcoes.categoria ?? classificarPorStatus(status);
    this.codigo = opcoes.codigo ?? codigoPadrao(this.categoria);
    this.requestId = opcoes.requestId ?? null;
    this.recuperavel = opcoes.recuperavel ?? categoriaRecuperavel(this.categoria);
  }
}

type Registro = Record<string, unknown>;
type DetalheDeValidacao = { loc?: unknown[]; msg?: unknown };

const PADRAO_INTERNO = new RegExp(
  [
    "traceback \\(most recent call last\\)",
    "\\bfile \"[^\"]+\"",
    "\\bline \\d+\\b",
    "\\b[A-Za-z_]*?(?:Exception|Error)\\b\\s*[:(]",
    "\\b(?:httpx|psycopg\\w*|sqlite3|sqlalchemy|uvicorn|starlette|fastapi|pydantic(?:_core)?|ollama)\\.",
    "\\b(?:postgresql|postgres|sqlite|redis|mongodb|mysql)://",
    "https?://",
    "\\b(?:host\\.docker\\.internal|localhost:\\d+|127\\.0\\.0\\.1|0\\.0\\.0\\.0)\\b",
    "\\b(?:econnrefused|etimedout|enotfound|all connection attempts failed|connection refused|internal server error|bad gateway)\\b",
    "\\b(?:bearer\\s+\\S+|client_secret|api_key|password=|token=|secret=)\\b",
    "\\b(?:select\\s+.+\\s+from|insert\\s+into|update\\s+\\S+\\s+set|delete\\s+from)\\b",
    "\\b(?:pgvector|make indice|python -m)\\b",
    "\\best_[0-9a-z_-]{4,}\\b",
    "<(?:!doctype|html|body|head|pre|div|span|script)\\b",
  ].join("|"),
  "i",
);

const ROTULOS_CAMPOS: Record<string, string> = {
  email: "E-mail",
  senha: "Senha",
  senha_atual: "Senha atual",
  nova_senha: "Nova senha",
  nome: "Nome",
  pergunta: "Pergunta",
  arquivo: "Arquivo",
  horas_sono: "Horas de sono",
  horas_estimadas: "Horas estimadas",
  energia: "Energia",
  estresse: "Estresse",
  dificuldade: "Dificuldade",
  titulo: "Título",
  disciplina: "Disciplina",
  dias_semana: "Dias da semana",
  inicio: "Início",
  fim: "Fim",
  cronotipo: "Cronotipo",
};

function ehRegistro(valor: unknown): valor is Registro {
  return typeof valor === "object" && valor !== null && !Array.isArray(valor);
}

function textoLimpo(valor: unknown): string | null {
  return typeof valor === "string" && valor.trim() ? valor.trim() : null;
}

function normalizarRequestId(valor: unknown): string | null {
  const texto = textoLimpo(valor);
  if (!texto || texto.length > 64) return null;
  return /^[A-Za-z0-9._:-]+$/.test(texto) ? texto : null;
}

function categoriaRecuperavel(categoria: CategoriaErroApi): boolean {
  return [
    "api_indisponivel",
    "modelo_indisponivel",
    "servico_externo",
    "servico_indisponivel",
    "tempo_limite",
    "ocupado",
    "resposta_invalida",
    "erro_inesperado",
  ].includes(categoria);
}

function codigoPadrao(categoria: CategoriaErroApi): string {
  const mapa: Record<CategoriaErroApi, string> = {
    cancelado: "REQUISICAO_CANCELADA",
    api_indisponivel: "API_INDISPONIVEL",
    modelo_indisponivel: "MODELO_INDISPONIVEL",
    servico_externo: "SERVICO_EXTERNO_INDISPONIVEL",
    servico_indisponivel: "SERVICO_INDISPONIVEL",
    tempo_limite: "TEMPO_LIMITE",
    ocupado: "SERVICO_OCUPADO",
    nao_autenticado: "NAO_AUTENTICADO",
    sessao_expirada: "SESSAO_EXPIRADA",
    permissao: "PERMISSAO_INSUFICIENTE",
    nao_encontrado: "NAO_ENCONTRADO",
    conflito: "CONFLITO",
    validacao: "ERRO_VALIDACAO",
    resposta_invalida: "RESPOSTA_INVALIDA",
    erro_inesperado: "ERRO_INESPERADO",
  };
  return mapa[categoria];
}

function classificarPorStatus(status: number, publica = false): CategoriaErroApi {
  if (status === 0) return "api_indisponivel";
  if (status === 401) return publica ? "nao_autenticado" : "sessao_expirada";
  if (status === 403) return "permissao";
  if (status === 404) return "nao_encontrado";
  if (status === 408 || status === 504) return "tempo_limite";
  if (status === 409) return "conflito";
  if (status === 400 || status === 413 || status === 415 || status === 422) return "validacao";
  if (status === 429) return "ocupado";
  if (status === 502) return "servico_externo";
  if (status === 503) return "servico_indisponivel";
  return "erro_inesperado";
}

function classificarErro(
  status: number,
  codigoBruto: string | null,
  textoReferencia: string,
  caminho: string,
  publica: boolean,
): CategoriaErroApi {
  const codigo = (codigoBruto ?? "").toUpperCase();
  const pista = `${codigo} ${textoReferencia}`.toLowerCase();

  if (status === 401) return publica ? "nao_autenticado" : "sessao_expirada";
  if (status === 403 || codigo.includes("PERMISSAO") || codigo.includes("FORBIDDEN")) return "permissao";
  if (status === 404 || codigo.includes("NAO_ENCONTRADO") || codigo.includes("NOT_FOUND")) return "nao_encontrado";
  if (status === 409 || codigo.includes("CONFLITO") || codigo.includes("CONFLICT")) return "conflito";
  if (status === 408 || status === 504 || codigo.includes("TIMEOUT") || codigo.includes("TEMPO_LIMITE")) {
    return "tempo_limite";
  }
  if (status === 429 || codigo.includes("RATE_LIMIT") || codigo.includes("OCUPADO")) return "ocupado";
  if (status === 400 || status === 413 || status === 415 || status === 422 || codigo.includes("VALIDA")) {
    return "validacao";
  }
  if (status === 502 || codigo.includes("EXTERNO") || codigo.includes("OAUTH") || caminho.includes("/agenda")) {
    if (status >= 500) return "servico_externo";
  }
  if (
    status === 503 &&
    (/\b(ollama|modelo|llm|embedding|bge-m3|qwen|gemma|llama|whisper|transcri|extra[cç][aã]o)\b/i.test(pista) ||
      caminho.startsWith("/assistente/") ||
      caminho.startsWith("/multimodal/"))
  ) {
    if (!/\b(pgvector|índice|indice|postgres|banco|cole[cç][aã]o)\b/i.test(pista)) {
      return "modelo_indisponivel";
    }
  }
  return classificarPorStatus(status, publica);
}

function mensagemPadraoCategoria(categoria: CategoriaErroApi, status?: number): string {
  switch (categoria) {
    case "cancelado":
      return "A operação foi cancelada.";
    case "api_indisponivel":
      return "Não foi possível conectar à API do StudyBuddy. Verifique se o servidor está em execução e tente novamente.";
    case "modelo_indisponivel":
      return "O serviço de modelos locais está indisponível no momento. Tente novamente em instantes.";
    case "servico_externo":
      return "Não foi possível concluir a comunicação com o serviço externo. Tente novamente em instantes.";
    case "servico_indisponivel":
      return "O serviço necessário está temporariamente indisponível. Tente novamente em instantes.";
    case "tempo_limite":
      return "O processamento demorou mais do que o tempo limite permitido. Tente novamente.";
    case "ocupado":
      return "O serviço está ocupado com outras solicitações no momento. Aguarde alguns instantes e tente novamente.";
    case "nao_autenticado":
      return "Não foi possível autenticar suas credenciais.";
    case "sessao_expirada":
      return "Sua sessão expirou ou não é mais válida. Entre novamente para continuar.";
    case "permissao":
      return "Você não tem permissão para concluir esta operação.";
    case "nao_encontrado":
      return "O registro solicitado não foi encontrado.";
    case "conflito":
      return "Os dados enviados entraram em conflito com o estado atual. Atualize a tela e tente novamente.";
    case "validacao":
      if (status === 413) return "O arquivo enviado excede o tamanho máximo permitido.";
      if (status === 415) return "O formato do arquivo enviado não é aceito.";
      return "Alguns dados enviados são inválidos. Revise os campos e tente novamente.";
    case "resposta_invalida":
      return "A API retornou uma resposta inválida ou incompleta. Tente novamente.";
    case "erro_inesperado":
      return "Ocorreu uma falha inesperada no servidor. Tente novamente em instantes.";
  }
}

function traduzirMensagemValidacao(bruta: string): string {
  const semPrefixo = bruta.replace(/^Value error,\s*/i, "").trim();
  const minChars = semPrefixo.match(/^String should have at least (\d+) characters?$/i);
  if (minChars) return `use pelo menos ${minChars[1]} caracteres`;
  const maxChars = semPrefixo.match(/^String should have at most (\d+) characters?$/i);
  if (maxChars) return `use no máximo ${maxChars[1]} caracteres`;
  if (/^Field required$/i.test(semPrefixo)) return "campo obrigatório";
  if (/valid email address/i.test(semPrefixo)) return "informe um e-mail válido";
  const maiorIgual = semPrefixo.match(/^Input should be greater than or equal to ([\d.-]+)$/i);
  if (maiorIgual) return `deve ser maior ou igual a ${maiorIgual[1]}`;
  const menorIgual = semPrefixo.match(/^Input should be less than or equal to ([\d.-]+)$/i);
  if (menorIgual) return `deve ser menor ou igual a ${menorIgual[1]}`;
  return semPrefixo;
}

function sanitizarFrase(frase: string | null): string | null {
  if (!frase) return null;
  const compacta = frase.replace(/\s+/g, " ").trim();
  if (!compacta || PADRAO_INTERNO.test(compacta)) return null;
  if ((compacta.startsWith("{") && compacta.endsWith("}")) || (compacta.startsWith("[") && compacta.endsWith("]"))) {
    return null;
  }
  return compacta.length > TETO_MENSAGEM ? `${compacta.slice(0, TETO_MENSAGEM)}…` : compacta;
}

function normalizarListaValidacao(itens: unknown[]): string | null {
  const partes: string[] = [];
  for (const item of itens) {
    if (!ehRegistro(item)) continue;
    const bruto = textoLimpo((item as DetalheDeValidacao).msg);
    const msg = sanitizarFrase(bruto ? traduzirMensagemValidacao(bruto) : null);
    if (!msg) continue;
    const locLista = (item as DetalheDeValidacao).loc;
    const loc = Array.isArray(locLista)
      ? locLista
          .filter((parte) => parte !== "body" && parte !== "query" && parte !== "path")
          .map((parte) => ROTULOS_CAMPOS[String(parte)] ?? String(parte))
          .join(" · ")
      : "";
    partes.push(loc ? `${loc}: ${msg}` : msg);
  }
  return partes.length > 0 ? partes.join("; ") : null;
}

function extrairEnvelopeErro(dados: unknown) {
  if (!ehRegistro(dados)) {
    return { codigo: null, mensagem: null, requestId: null, textoBruto: "" };
  }
  const erroAninhado = ehRegistro(dados.erro) ? dados.erro : ehRegistro(dados.error) ? dados.error : null;
  const detalheObj = ehRegistro(dados.detail) ? dados.detail : null;

  const codigo =
    textoLimpo(dados.codigo) ??
    textoLimpo(dados.code) ??
    textoLimpo(erroAninhado?.codigo) ??
    textoLimpo(erroAninhado?.code) ??
    textoLimpo(detalheObj?.codigo) ??
    textoLimpo(detalheObj?.code);

  const requestId =
    normalizarRequestId(dados.request_id) ??
    normalizarRequestId(erroAninhado?.request_id) ??
    normalizarRequestId(detalheObj?.request_id);

  const mensagemDireta =
    textoLimpo(dados.mensagem) ??
    textoLimpo(dados.message) ??
    textoLimpo(erroAninhado?.mensagem) ??
    textoLimpo(erroAninhado?.message) ??
    textoLimpo(detalheObj?.mensagem) ??
    textoLimpo(detalheObj?.message) ??
    (typeof dados.detail === "string" ? textoLimpo(dados.detail) : null);

  const mensagemValidacao = Array.isArray(dados.detail)
    ? normalizarListaValidacao(dados.detail)
    : Array.isArray(dados.erros)
      ? normalizarListaValidacao(dados.erros)
      : null;

  const textoBruto = mensagemDireta ?? mensagemValidacao ?? "";
  const mensagem = mensagemValidacao ?? sanitizarFrase(mensagemDireta);

  return { codigo, mensagem, requestId, textoBruto };
}

export function ehCancelamento(erro: unknown): boolean {
  if (erro instanceof ApiError) return erro.categoria === "cancelado";
  if (typeof DOMException !== "undefined" && erro instanceof DOMException && erro.name === "AbortError") {
    return true;
  }
  return erro instanceof Error && erro.name === "AbortError";
}

export function descreverFalha(
  erro: unknown,
  fallback = "Não foi possível concluir a operação. Tente novamente.",
): {
  mensagem: string;
  requestId: string | null;
  categoria?: CategoriaErroApi;
  recuperavel: boolean;
} {
  if (erro instanceof ApiError) {
    return {
      mensagem: erro.detail || fallback,
      requestId: erro.requestId,
      categoria: erro.categoria,
      recuperavel: erro.recuperavel,
    };
  }
  if (typeof erro === "string" && erro.trim()) {
    return { mensagem: erro.trim(), requestId: null, recuperavel: false };
  }
  if (erro instanceof TypeError) {
    return {
      mensagem: mensagemPadraoCategoria("api_indisponivel"),
      requestId: null,
      categoria: "api_indisponivel",
      recuperavel: true,
    };
  }
  return { mensagem: fallback, requestId: null, recuperavel: true };
}

export async function consultarSaude(signal?: AbortSignal): Promise<EstadoSaude> {
  if (MODO === "mock") {
    return { status: "mock", ollama: "mock", indice: { existe: true, trechos: 0 } };
  }
  return api<EstadoSaude>("/health", { signal });
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  // O modo mock só opera quando configurado explicitamente via NEXT_PUBLIC_API_MODE=mock.
  if (MODO === "mock") {
    const mock = respostaMock(init?.method ?? "GET", path, init?.body);
    if (mock.encontrada) return mock.corpo as T;
  }

  // Sessão ([8.2]): toda chamada leva o token; a API resolve o estudante por ele, nunca pelo corpo.
  const sessao = obterSessao();
  const headers = new Headers(init?.headers);
  if (sessao) headers.set("Authorization", `Bearer ${sessao.token}`);

  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { cache: "no-store", ...init, headers });
  } catch (falha) {
    if (init?.signal?.aborted || ehCancelamento(falha)) {
      throw falha instanceof Error ? falha : new DOMException("Requisição cancelada.", "AbortError");
    }
    if (falha instanceof Error && falha.name === "TimeoutError") {
      throw new ApiError(0, mensagemPadraoCategoria("tempo_limite"), {
        categoria: "tempo_limite",
        codigo: "TEMPO_LIMITE",
        recuperavel: true,
      });
    }
    // Falha de rede nunca limpa a sessão nem faz fallback silencioso para mocks.
    throw new ApiError(0, mensagemPadraoCategoria("api_indisponivel"), {
      categoria: "api_indisponivel",
      codigo: "API_INDISPONIVEL",
      recuperavel: true,
    });
  }

  const requestIdHeader = normalizarRequestId(res.headers.get("X-Request-ID"));
  if (res.status === 204 || res.status === 205) return undefined as T;

  const corpo = await res.text();
  let dados: unknown;
  if (corpo.trim()) {
    try {
      dados = JSON.parse(corpo);
    } catch {
      dados = undefined;
    }
  }

  const caminhoLimpo = path.split("?")[0];
  const chamadaPublica = ["/conta/login", "/conta/cadastro", "/conta/termo", "/conta/sair", "/health"].includes(
    caminhoLimpo,
  );

  if (!res.ok) {
    // Sessão inválida/expirada (HTTP 401 em rota autenticada): limpa sessão e redireciona preservando destino.
    if (res.status === 401 && !chamadaPublica && typeof window !== "undefined") {
      const atual = obterSessao();
      const { pathname, search, hash } = window.location;
      if (
        pathname !== "/entrar" &&
        pathname !== "/cadastro" &&
        (!atual || atual.token === sessao?.token)
      ) {
        limparSessao({ expirada: Boolean(sessao || atual) });
        window.location.replace(urlEntrada(pathname + search + hash));
      }
    }

    const envelope = extrairEnvelopeErro(dados);
    const categoria = classificarErro(
      res.status,
      envelope.codigo,
      envelope.textoBruto,
      caminhoLimpo,
      chamadaPublica,
    );
    const mensagem = envelope.mensagem ?? mensagemPadraoCategoria(categoria, res.status);
    const codigo = sanitizarFrase(envelope.codigo) ?? codigoPadrao(categoria);

    throw new ApiError(res.status, mensagem, {
      codigo,
      categoria,
      requestId: envelope.requestId ?? requestIdHeader,
      recuperavel: categoriaRecuperavel(categoria),
    });
  }

  if (dados === undefined) {
    throw new ApiError(res.status, mensagemPadraoCategoria("resposta_invalida"), {
      codigo: "RESPOSTA_INVALIDA",
      categoria: "resposta_invalida",
      requestId: requestIdHeader,
      recuperavel: true,
    });
  }

  return dados as T;
}
