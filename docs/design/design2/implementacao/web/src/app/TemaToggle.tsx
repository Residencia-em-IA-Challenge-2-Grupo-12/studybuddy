"use client";

import { useEffect, useState } from "react";

type Tema = "claro" | "escuro";

const CHAVE = "studybuddy.tema";

/** Alterna o tema manualmente. Sem escolha salva, segue a preferência do sistema.
 *  O atributo `data-tema` no <html> vence o `prefers-color-scheme` no CSS. */
export function TemaToggle() {
  const [tema, setTema] = useState<Tema>("claro");

  useEffect(() => {
    let salvo: string | null = null;
    try {
      salvo = window.localStorage.getItem(CHAVE);
    } catch {
      // localStorage bloqueado: segue o sistema
    }

    const sistema = window.matchMedia("(prefers-color-scheme: dark)").matches ? "escuro" : "claro";
    const atual: Tema = salvo === "claro" || salvo === "escuro" ? salvo : sistema;

    setTema(atual);
    document.documentElement.dataset.tema = atual;
  }, []);

  function alternar() {
    const novo: Tema = tema === "escuro" ? "claro" : "escuro";
    setTema(novo);
    document.documentElement.dataset.tema = novo;
    try {
      window.localStorage.setItem(CHAVE, novo);
    } catch {
      // sem persistência, a troca continua valendo nesta aba
    }
  }

  return (
    <button
      type="button"
      className="site__tema"
      onClick={alternar}
      aria-label={tema === "escuro" ? "Usar tema claro" : "Usar tema escuro"}
    >
      {tema === "escuro" ? "Tema claro" : "Tema escuro"}
    </button>
  );
}
