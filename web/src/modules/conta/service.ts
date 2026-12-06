import { api } from "@/lib/api";
import { limparSessao, salvarSessao, type Sessao } from "@/lib/sessao";

import type { Conta, Exclusao, Termo } from "./types";

const json = (metodo: string, dados?: unknown): RequestInit => ({
  method: metodo,
  headers: { "Content-Type": "application/json" },
  body: dados === undefined ? undefined : JSON.stringify(dados),
});

export const obterTermo = () => api<Termo>("/conta/termo");

export async function cadastrar(dados: {
  email: string;
  senha: string;
  nome: string;
  consentimento: boolean;
  termo_versao: string;
}): Promise<Sessao> {
  const sessao = await api<Sessao>("/conta/cadastro", json("POST", dados));
  salvarSessao(sessao);
  return sessao;
}

export async function entrar(email: string, senha: string): Promise<Sessao> {
  const sessao = await api<Sessao>("/conta/login", json("POST", { email, senha }));
  salvarSessao(sessao);
  return sessao;
}

export async function sair(): Promise<void> {
  try {
    await api<unknown>("/conta/sair", json("POST"));
  } catch {
    // 204 sem corpo cai aqui; a sessão local sai de qualquer jeito
  } finally {
    limparSessao();
  }
}

export const minhaConta = () => api<Conta>("/conta/eu");

export async function excluirConta(senha: string): Promise<Exclusao> {
  const r = await api<Exclusao>("/conta", json("DELETE", { senha }));
  limparSessao();
  return r;
}
