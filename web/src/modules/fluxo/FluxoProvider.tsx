"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState, useSyncExternalStore } from "react";

import { assinarSessao, estudanteDoArmazenamento } from "@/lib/sessao";

import type { CheckIn, ContextoEstudante, EscalasCheckIn, Material } from "./types";

const CHAVE_LEGADA = "studybuddy.fluxo.v1";
const estudanteNoServidor = () => null;

export type EstadoFluxo = {
  contexto: ContextoEstudante | null;
  checkin: CheckIn | null;
  /** As quatro escalas da issue. `checkin` carrega os três campos do contrato; estas sobram
   *  e ficam guardadas para não descartar o que o estudante respondeu. */
  escalas: EscalasCheckIn | null;
  materiais: Material[] | null;
};

const VAZIO: EstadoFluxo = { contexto: null, checkin: null, escalas: null, materiais: null };

type Fluxo = EstadoFluxo & {
  hidratado: boolean;
  definir: (parcial: Partial<EstadoFluxo>) => void;
  limpar: () => void;
};

function ehObjeto(valor: unknown): valor is Record<string, unknown> {
  return typeof valor === "object" && valor !== null && !Array.isArray(valor);
}

const numero = (valor: unknown) => typeof valor === "number" && Number.isFinite(valor);

/** Valida o formato lido do localStorage. Dado de versão antiga ou editado à mão é descartado
 *  (campo a campo), em vez de entrar no estado e quebrar as telas depois. */
function hidratar(salvo: unknown): EstadoFluxo {
  if (!ehObjeto(salvo)) return VAZIO;

  const contexto =
    ehObjeto(salvo.contexto) &&
    typeof salvo.contexto.cronotipo === "string" &&
    typeof salvo.contexto.semana_inicio === "string" &&
    ehObjeto(salvo.contexto.checkin)
      ? (salvo.contexto as unknown as ContextoEstudante)
      : null;
  // Sem contexto válido o resto não tem a que se ligar: recomeça do onboarding.
  if (!contexto) return VAZIO;

  const c = salvo.checkin;
  const checkin =
    ehObjeto(c) && numero(c.energia) && numero(c.horas_sono) && numero(c.estresse) ? (c as unknown as CheckIn) : null;

  const escalas = ehObjeto(salvo.escalas) ? (salvo.escalas as unknown as EscalasCheckIn) : null;

  const materiais =
    Array.isArray(salvo.materiais) &&
    salvo.materiais.every(
      (m) => ehObjeto(m) && typeof m.id === "string" && typeof m.titulo === "string" && numero(m.horas_estimadas),
    )
      ? (salvo.materiais as Material[])
      : null;

  return { contexto, checkin, escalas: checkin ? escalas : null, materiais };
}

const Contexto = createContext<Fluxo | null>(null);

export function FluxoProvider({ children }: { children: React.ReactNode }) {
  const estudante = useSyncExternalStore(assinarSessao, estudanteDoArmazenamento, estudanteNoServidor);
  const chave = estudante ? `studybuddy.fluxo.v2:${estudante}` : null;
  const [registro, setRegistro] = useState<{ chave: string | null; estado: EstadoFluxo }>();
  const hidratado = registro?.chave === chave;
  const estado = hidratado ? registro.estado : VAZIO;

  useEffect(() => {
    let estado = VAZIO;
    try {
      const bruto = chave && window.localStorage.getItem(chave);
      if (bruto) estado = hidratar(JSON.parse(bruto));
    } catch {
      // localStorage bloqueado ou conteúdo inválido
    }
    setRegistro({ chave, estado });
  }, [chave]);

  useEffect(() => {
    if (!hidratado || !chave || estudanteDoArmazenamento() !== estudante) return;
    try {
      if (estado !== VAZIO) window.localStorage.setItem(chave, JSON.stringify(estado));
    } catch {
      // sem persistência, o fluxo continua funcionando nesta aba
    }
  }, [chave, estado, estudante, hidratado]);

  const definir = useCallback((parcial: Partial<EstadoFluxo>) => {
    if (!chave || estudanteDoArmazenamento() !== estudante) return;
    setRegistro((atual) => ({
      chave,
      estado: { ...(atual?.chave === chave ? atual.estado : VAZIO), ...parcial },
    }));
  }, [chave, estudante]);

  const limpar = useCallback(() => {
    try {
      if (chave) window.localStorage.removeItem(chave);
      window.localStorage.removeItem(CHAVE_LEGADA);
    } catch {
      // O estado em memória também é descartado quando o armazenamento está bloqueado.
    }
    setRegistro((atual) => atual?.chave === chave ? { chave, estado: VAZIO } : atual);
  }, [chave]);

  const valor = useMemo<Fluxo>(
    () => ({ ...estado, hidratado, definir, limpar }),
    [estado, hidratado, definir, limpar],
  );

  return <Contexto.Provider value={valor}>{children}</Contexto.Provider>;
}

export function useFluxo(): Fluxo {
  const valor = useContext(Contexto);
  if (!valor) throw new Error("useFluxo precisa estar dentro de <FluxoProvider>");
  return valor;
}
