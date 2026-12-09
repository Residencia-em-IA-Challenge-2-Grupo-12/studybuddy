import { respostaMock } from "./mock";
import { MODO } from "./modo";
import type { ErroDetalhe } from "./contrato-jornada";
import { limparSessao, obterSessao } from "./sessao";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

const TETO_DO_CORPO = 300;

/** Erro da API com o status preservado. O corpo vem em três formatos (ver §1.2 do plano):
 *  503/504 -> {detail: string}; 422 -> {detail: [{loc, msg}]}; 500 -> text/plain. */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly body: string;

  readonly erro?: ErroDetalhe;

  constructor(status: number, detail: string, body = "", erro?: ErroDetalhe) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.body = body;
    this.erro = erro;
  }
}

type DetalheDeValidacao = { loc?: unknown[]; msg?: string };

/** Normaliza os três formatos de erro do FastAPI em uma frase legível. */
function normalizarDetalhe(detalhe: unknown, corpo: string, status: number): string {
  if (typeof detalhe === "string" && detalhe.trim()) return detalhe.trim();

  if (Array.isArray(detalhe) && detalhe.length > 0) {
    const partes = (detalhe as DetalheDeValidacao[]).map((item) => {
      const msg = typeof item?.msg === "string" ? item.msg : JSON.stringify(item);
      const campo = Array.isArray(item?.loc)
        ? item.loc.filter((parte) => parte !== "body").join(".")
        : "";
      return campo ? `${campo}: ${msg}` : msg;
    });
    return partes.join("; ");
  }

  const texto = corpo.trim();
  if (!texto) return `A API respondeu ${status} sem corpo.`;
  return texto.length > TETO_DO_CORPO ? `${texto.slice(0, TETO_DO_CORPO)}…` : texto;
}

const ehJornada = (path: string) => path.startsWith("/api/v1/");

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  // No modo mock, o caminho registrado responde local; o que não está registrado segue para a rede,
  // para que a tela do assistente continue funcionando contra a API real no mesmo servidor.
  if (MODO === "mock") {
    const mock = respostaMock(init?.method ?? "GET", path, init?.body);
    if (mock.falha) throw new ApiError(mock.falha.status, mock.falha.erro.mensagem, "", mock.falha.erro);
    if (mock.encontrada) return mock.corpo as T;
    if (ehJornada(path)) throw new ApiError(404, "Rota indisponível no modo mock.");
  }

  const headers = new Headers(init?.headers);
  const sessao = obterSessao();
  if (sessao && !headers.has("Authorization")) headers.set("Authorization", `Bearer ${sessao.token}`);
  const tokenEnviado = /^Bearer\s+(\S+)$/i.exec(headers.get("Authorization") ?? "")?.[1];
  const res = await fetch(`${API_URL}${path}`, { cache: "no-store", ...init, headers });

  // Sempre texto primeiro: o 500 do FastAPI é text/plain e não tem JSON para ler.
  const corpo = await res.text();
  let dados: unknown;
  try {
    dados = corpo ? JSON.parse(corpo) : undefined;
  } catch {
    dados = undefined;
  }

  if (!res.ok) {
    if (
      res.status === 401 && tokenEnviado && obterSessao()?.token === tokenEnviado &&
      !(path === "/api/v1/eu" && init?.method === "DELETE") &&
      !path.startsWith("/conta/") && !path.startsWith("/api/v1/auth/") && typeof window !== "undefined"
    ) {
      limparSessao();
      const volta = encodeURIComponent(window.location.pathname + window.location.search);
      window.location.assign(`/entrar?volta=${volta}`);
    }
    const falha = dados as { erro?: ErroDetalhe; detail?: unknown } | undefined;
    if (typeof falha?.erro?.mensagem === "string") {
      throw new ApiError(res.status, falha.erro.mensagem, corpo, falha.erro);
    }
    if (res.status === 404 && ehJornada(path)) {
      throw new ApiError(404, "Este servidor ainda não disponibiliza o contrato da jornada.", corpo);
    }
    throw new ApiError(res.status, normalizarDetalhe(falha?.detail, corpo, res.status), corpo);
  }

  if (res.status === 204) return undefined as T;

  if (dados === undefined) {
    throw new ApiError(res.status, normalizarDetalhe(undefined, corpo, res.status), corpo);
  }

  return dados as T;
}
