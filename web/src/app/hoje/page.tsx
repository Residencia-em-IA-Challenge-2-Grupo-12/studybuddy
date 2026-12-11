"use client";

import Link from "next/link";

import { useSessao } from "@/modules/conta/SessaoProvider";
import "@/modules/conta/components/conta.css";

export default function HojePage() {
  const { conta, carregando } = useSessao();
  const primeiroNome = conta?.nome?.trim().split(/\s+/)[0] || "Estudante";
  const consentimentoRevogado = conta?.consentimento_ativo === false;

  return (
    <main className="conta-pagina">
      <header>
        <h1>{carregando && !conta ? "Olá!" : `Olá, ${primeiroNome}`}</h1>
        <p className="secundario">Acompanhe seu check-in diário, seu planejamento semanal e seus materiais.</p>
      </header>

      {consentimentoRevogado && (
        <div className="aviso-servico" role="status">
          <strong>Consentimento LGPD revogado</strong>
          <p className="texto-menor">
            A geração e o recálculo de planos estão pausados. Você pode consultar sua conta em{" "}
            <Link href="/conta/gerenciar">Gerenciar conta</Link>.
          </p>
        </div>
      )}

      <section className="conta-cartao" aria-labelledby="hoje-atalhos">
        <h2 id="hoje-atalhos">Atalhos do dia</h2>
        <div className="acoes">
          <Link className="botao botao--principal" href="/check-in">Fazer check-in</Link>
          <Link className="botao" href="/plano">Ver planejamento</Link>
          <Link className="botao" href="/materiais">Materiais</Link>
          <Link className="botao" href="/assistente">Abrir assistente</Link>
          <Link className="botao" href="/conta">Minha conta</Link>
        </div>
      </section>
    </main>
  );
}
