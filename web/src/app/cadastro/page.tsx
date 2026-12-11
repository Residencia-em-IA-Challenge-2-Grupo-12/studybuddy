"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { EntrarForm } from "@/modules/conta/components/EntrarForm";

function Conteudo() {
  const parametros = useSearchParams();
  return <EntrarForm key="cadastro" cadastro volta={parametros.get("volta")} />;
}

export default function CadastroPage() {
  return (
    <main className="acesso">
      <aside className="acesso__painel" aria-label="Sobre o StudyBuddy">
        <div>
          <p className="acesso__chamada">Estude no seu ritmo, sem culpa.</p>
          <p>Crie sua conta com consentimento explícito e ajuste sua rotina no onboarding.</p>
        </div>
      </aside>
      <section className="acesso__superficie" aria-label="Cadastro de conta">
        <Suspense fallback={<p role="status">Carregando formulário…</p>}>
          <Conteudo />
        </Suspense>
      </section>
    </main>
  );
}
