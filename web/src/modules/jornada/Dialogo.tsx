"use client";

import { useEffect, useId, useRef, type ReactNode } from "react";

export function Dialogo({ titulo, fechar, children }: { titulo: string; fechar: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();

  useEffect(() => {
    const dialogo = ref.current;
    const anterior = document.activeElement;
    if (!dialogo) return;
    dialogo.showModal();
    return () => {
      dialogo.close();
      if (anterior instanceof HTMLElement && anterior.isConnected) anterior.focus();
    };
  }, []);

  return (
    <dialog ref={ref} className="dialogo" aria-labelledby={id}
      onCancel={(evento) => { evento.preventDefault(); fechar(); }}>
      <header className="titulo-acoes">
        <h2 id={id}>{titulo}</h2>
        <button type="button" className="botao botao--secundario" onClick={fechar}>Fechar</button>
      </header>
      {children}
    </dialog>
  );
}
