import Link from "next/link";

import type { PendenciaProntidao } from "@/lib/contrato-jornada";

const DESTINOS: Record<string, { href: string; rotulo: string }> = {
  PERFIL: { href: "/onboarding", rotulo: "Revisar rotina" },
  CONSENTIMENTO_LLM: { href: "/conta", rotulo: "Abrir conta" },
  MATERIAIS: { href: "/materiais", rotulo: "Abrir materiais" },
  COMPROMISSOS: { href: "/compromissos", rotulo: "Revisar compromissos" },
};

export function Pendencias({ itens, checkin, previa }: {
  itens: PendenciaProntidao[]; checkin: () => void; previa: () => void;
}) {
  const conta = itens.filter((item) => item.escopo === "conta");
  const periodo = itens.filter((item) => item.escopo !== "conta");

  function listar(grupo: PendenciaProntidao[]) {
    return (
      <ul className="lista-pendencias">
        {grupo.map(({ codigo, mensagem, escopo }) => {
          const destino = DESTINOS[codigo];
          return (
            <li key={codigo}>
              <span>{mensagem}</span>
              {destino ? <Link href={destino.href}>{destino.rotulo}</Link> : codigo === "TEXTO" ? null : (
                <button type="button" className="botao-texto" onClick={escopo === "dia" ? checkin : previa}>
                  {escopo === "dia" ? "Abrir check-in" : "Gerar prévia"}
                </button>
              )}
            </li>
          );
        })}
      </ul>
    );
  }

  if (itens.length === 0) return null;
  return (
    <section className="aviso aviso--atencao" aria-label="Pendências para planejar">
      <h2>O que falta para planejar</h2>
      {conta.length > 0 && <div><h3>Configuração da conta</h3>{listar(conta)}</div>}
      {periodo.length > 0 && <div><h3>Esta semana e hoje</h3>{listar(periodo)}</div>}
    </section>
  );
}
