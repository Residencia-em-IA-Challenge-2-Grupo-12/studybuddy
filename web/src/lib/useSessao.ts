"use client";

import { useSyncExternalStore } from "react";

import { assinarSessao, obterSessao } from "./sessao";

export function useSessao() {
  return useSyncExternalStore(assinarSessao, obterSessao, () => undefined);
}
