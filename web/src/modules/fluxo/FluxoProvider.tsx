"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import type { PreviaPlanoOut } from "@/lib/contrato-jornada";
import { MODO } from "@/lib/modo";
import { useSessao } from "@/lib/useSessao";

import type { CheckIn, ContextoFluxo, EscalasCheckIn, Material } from "./types";

const CHAVE = "studybuddy.fluxo.v1";

export type EstadoFluxo = {
  contexto: ContextoFluxo | null;
  checkin: CheckIn | null;
  /** As quatro escalas da issue. `checkin` carrega os três campos do contrato; estas sobram
   *  e ficam guardadas para não descartar o que o estudante respondeu. */
  escalas: EscalasCheckIn | null;
  materiais: Material[] | null;
};

const VAZIO: EstadoFluxo = { contexto: null, checkin: null, escalas: null, materiais: null };

type Fluxo = EstadoFluxo & {
  hidratado: boolean;
  propostaMentor: PreviaPlanoOut | null;
  definirPropostaMentor: (proposta: PreviaPlanoOut | null) => void;
  sincronizarAgenda: boolean;
  definirSincronizarAgenda: (sincronizar: boolean) => void;
  definir: (parcial: Partial<EstadoFluxo>) => void;
  limpar: () => void;
};

function ehObjeto(valor: unknown): valor is Record<string, unknown> {
  return typeof valor === "object" && valor !== null && !Array.isArray(valor);
}

const numero = (valor: unknown) => typeof valor === "number" && Number.isFinite(valor);

/** Valida o formato lido do localStorage. Dado de versão antiga ou editado à mão é descartado
 *  (campo a campo), em vez de entrar no estado e quebrar as telas depois. */
function hidratar(salvo: unknown, estudanteId?: string): EstadoFluxo {
  if (!ehObjeto(salvo)) return VAZIO;

  const contexto =
    ehObjeto(salvo.contexto) &&
    typeof salvo.contexto.cronotipo === "string" &&
    typeof salvo.contexto.semana_inicio === "string" &&
    typeof salvo.contexto.estudante_id === "string" &&
    (!estudanteId || salvo.contexto.estudante_id === estudanteId)
      ? (salvo.contexto as unknown as ContextoFluxo)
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
  const estudanteId = useSessao()?.estudante_id;
  const chave = estudanteId ? `${CHAVE}.${estudanteId}` : MODO === "mock" ? CHAVE : null;
  return <FluxoDoEstudante key={chave} chave={chave} estudanteId={estudanteId}>{children}</FluxoDoEstudante>;
}

function FluxoDoEstudante({ chave, estudanteId, children }: {
  chave: string | null;
  estudanteId?: string;
  children: React.ReactNode;
}) {
  const [estado, setEstado] = useState<EstadoFluxo>(VAZIO);
  const [hidratado, setHidratado] = useState(false);
  const [propostaMentor, definirPropostaMentor] = useState<PreviaPlanoOut | null>(null);
  const [sincronizarAgenda, definirSincronizarAgenda] = useState(false);

  // O servidor renderiza vazio e o estado vem do localStorage depois da montagem: assim a
  // hidratação não diverge e os passos não piscam com dado de outra sessão.
  useEffect(() => {
    try {
      const bruto = chave && window.localStorage.getItem(chave);
      if (bruto) {
        setEstado(hidratar(JSON.parse(bruto), estudanteId));
      }
    } catch {
      // localStorage bloqueado ou conteúdo inválido: começa do zero
    }
    setHidratado(true);
  }, [chave, estudanteId]);

  useEffect(() => {
    if (!hidratado || !chave) return;
    try {
      window.localStorage.setItem(chave, JSON.stringify(estado));
    } catch {
      // sem persistência, o fluxo continua funcionando nesta aba
    }
  }, [estado, hidratado, chave]);

  const definir = useCallback((parcial: Partial<EstadoFluxo>) => {
    setEstado((atual) => ({ ...atual, ...parcial }));
  }, []);

  const limpar = useCallback(() => setEstado(VAZIO), []);

  const valor = useMemo<Fluxo>(
    () => ({
      ...estado, hidratado, definir, limpar,
      propostaMentor, definirPropostaMentor, sincronizarAgenda, definirSincronizarAgenda,
    }),
    [estado, hidratado, definir, limpar, propostaMentor, sincronizarAgenda],
  );

  return <Contexto.Provider value={valor}>{children}</Contexto.Provider>;
}

export function useFluxo(): Fluxo {
  const valor = useContext(Contexto);
  if (!valor) throw new Error("useFluxo precisa estar dentro de <FluxoProvider>");
  return valor;
}
