"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { EntrarForm } from "@/modules/conta/components/EntrarForm";

function Conteudo() {
  const parametros = useSearchParams();
  const cadastro = parametros.get("modo") === "cadastro";
  return <EntrarForm key={cadastro ? "cadastro" : "login"} cadastro={cadastro} volta={parametros.get("volta")} />;
}

export default function EntrarPage() {
  return (
    <main className="acesso">
      <aside className="acesso__painel" aria-label="Sobre o StudyBuddy">
        <div>
          <p className="acesso__chamada">Estude no seu ritmo, sem culpa.</p>
          <p>Um ciclo semanal que se ajusta à sua energia, aos seus prazos e ao seu descanso.</p>
        </div>
      </aside>
      <section className="acesso__superficie" aria-label="Acesso à conta">
        <Suspense fallback={<p role="status">Carregando formulário…</p>}>
          <Conteudo />
        </Suspense>
      </section>
    </main>
  );
}
