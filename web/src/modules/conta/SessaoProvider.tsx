"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import { ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { assinarSessao, limparSessao, temSessao } from "@/lib/sessao";

import { iniciaisDaConta, minhaConta } from "./service";
import type { Conta } from "./types";

type SessaoContexto = {
  autenticado: boolean | undefined;
  conta: Conta | null;
  iniciais: string;
  carregando: boolean;
  erro: unknown;
  atualizarConta: (nova: Conta) => void;
  recarregar: () => Promise<void>;
  encerrarLocal: () => void;
};

const Contexto = createContext<SessaoContexto | null>(null);

const sessaoNoServidor = () => undefined;

export function SessaoProvider({ children }: { children: ReactNode }) {
  const possuiToken = useSyncExternalStore(assinarSessao, temSessao, sessaoNoServidor);
  const autenticado = MODO === "mock" ? true : possuiToken;

  const [conta, setConta] = useState<Conta | null>(null);
  const [carregando, setCarregando] = useState(false);
  const [erro, setErro] = useState<unknown>();

  const carregar = useCallback(async (signal?: AbortSignal) => {
    setCarregando(true);
    setErro(undefined);
    try {
      const dados = await minhaConta(signal);
      if (!signal?.aborted) setConta(dados);
    } catch (falha) {
      if (!signal?.aborted && !ehCancelamento(falha)) setErro(falha);
    } finally {
      if (!signal?.aborted) setCarregando(false);
    }
  }, []);

  useEffect(() => {
    if (autenticado !== true) {
      setConta(null);
      setErro(undefined);
      setCarregando(false);
      return;
    }
    const controle = new AbortController();
    void carregar(controle.signal);
    return () => controle.abort();
  }, [autenticado, carregar]);

  const atualizarConta = useCallback((nova: Conta) => {
    setConta(nova);
    setErro(undefined);
  }, []);

  const recarregar = useCallback(async () => {
    if (autenticado !== true) return;
    await carregar();
  }, [autenticado, carregar]);

  const encerrarLocal = useCallback(() => {
    limparSessao();
    setConta(null);
    setErro(undefined);
  }, []);

  const valor = useMemo<SessaoContexto>(
    () => ({
      autenticado,
      conta,
      iniciais: iniciaisDaConta(conta),
      carregando,
      erro,
      atualizarConta,
      recarregar,
      encerrarLocal,
    }),
    [autenticado, conta, carregando, erro, atualizarConta, recarregar, encerrarLocal],
  );

  return <Contexto.Provider value={valor}>{children}</Contexto.Provider>;
}

export function useSessao(): SessaoContexto {
  const ctx = useContext(Contexto);
  if (!ctx) throw new Error("useSessao precisa estar dentro de <SessaoProvider>");
  return ctx;
}
