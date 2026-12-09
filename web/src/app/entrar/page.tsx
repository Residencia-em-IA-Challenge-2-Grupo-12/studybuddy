"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { EntrarForm } from "@/modules/conta/components/EntrarForm";

function Conteudo() {
  const parametros = useSearchParams();
  return (
    <>
      {parametros.get("excluida") === "1" && <p className="aviso aviso--sucesso" role="status">Conta excluída.</p>}
      <EntrarForm volta={parametros.get("volta") ?? "/onboarding"} />
    </>
  );
}

export default function EntrarPage() {
  return (
    <main id="conteudo" tabIndex={-1} className="pagina">
      <h1 className="fluxo__titulo">Entrar no StudyBuddy</h1>
      <Suspense fallback={null}>
        <Conteudo />
      </Suspense>
    </main>
  );
}
