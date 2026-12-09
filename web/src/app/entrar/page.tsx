"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { EntrarForm } from "@/modules/conta/components/EntrarForm";

function Conteudo() {
  const volta = useSearchParams().get("volta") ?? "/onboarding";
  return <EntrarForm volta={volta} />;
}

export default function EntrarPage() {
  return (
    <main className="pagina">
      <h1 className="fluxo__titulo">Entrar no StudyBuddy</h1>
      <Suspense fallback={null}>
        <Conteudo />
      </Suspense>
    </main>
  );
}
