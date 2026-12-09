"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { MODO } from "@/lib/modo";
import { useSessao } from "@/lib/useSessao";
import { FluxoProvider } from "../FluxoProvider";

export function AcessoJornada({ children }: { children: ReactNode }) {
  const sessao = useSessao();
  const caminho = usePathname();
  const volta = encodeURIComponent(caminho);
  if (sessao === undefined) {
    return <main id="conteudo" tabIndex={-1} className="pagina"><p role="status">Carregando a sessão.</p></main>;
  }
  if (sessao?.consentimento_lgpd_pendente || (!sessao && MODO === "real")) {
    const entrada = sessao ? "/auth/google/retorno" : "/entrar";
    return (
      <main id="conteudo" tabIndex={-1} className="pagina">
        <h1>Entre na sua bancada</h1>
        <p>Use sua conta StudyBuddy para acessar seu plano, agenda e check-ins.</p>
        <Link href={`${entrada}?volta=${volta}`} className="botao botao--principal">
          {sessao ? "Revisar o termo LGPD" : "Entrar no StudyBuddy"}
        </Link>
      </main>
    );
  }
  return <FluxoProvider>{children}</FluxoProvider>;
}
