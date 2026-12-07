import { api } from "@/lib/api";
import { limparSessao, obterSessao, salvarSessao, type SessaoRecebida } from "@/lib/sessao";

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
}): Promise<SessaoRecebida> {
  const sessao = await api<SessaoRecebida>("/conta/cadastro", json("POST", dados));
  salvarSessao(sessao);
  return sessao;
}

export async function entrar(email: string, senha: string): Promise<SessaoRecebida> {
  const sessao = await api<SessaoRecebida>("/conta/login", json("POST", { email, senha }));
  salvarSessao(sessao);
  return sessao;
}

export async function sair(): Promise<void> {
  const token = obterSessao()?.token;
  try {
    await api<void>("/conta/sair", json("POST"));
  } catch {
    // Encerra a sessão desta aba mesmo se o servidor estiver indisponível.
  } finally {
    if (obterSessao()?.token === token) limparSessao();
  }
}

export const minhaConta = () => api<Conta>("/conta/eu");

export async function excluirConta(senha: string): Promise<Exclusao> {
  const token = obterSessao()?.token;
  const r = await api<Exclusao>("/conta", json("DELETE", { senha }));
  if (obterSessao()?.token === token) limparSessao();
  return r;
}
