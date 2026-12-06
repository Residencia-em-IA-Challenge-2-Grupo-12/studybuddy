"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { TemaToggle } from "./TemaToggle";

const PASSOS_DO_FLUXO = ["/onboarding", "/check-in", "/plano"];
const ROTAS_DE_MATERIAIS = ["/materiais", "/upload"];
const ROTAS_DE_CONTA = ["/conta", "/login", "/cadastro"];

/** Marca com presença e navegação em uma linha no desktop. O fluxo de estudo
 *  aparece como um destino único; os quatro passos ficam na casca de cada página. */
const LINKS = [
  { href: "/", rotulo: "Assistente", ativo: (caminho: string) => caminho === "/" },
  {
    href: "/onboarding",
    rotulo: "Fluxo de estudo",
    ativo: (caminho: string) => PASSOS_DO_FLUXO.includes(caminho),
  },
  {
    href: "/materiais",
    rotulo: "Materiais",
    ativo: (caminho: string) => ROTAS_DE_MATERIAIS.includes(caminho),
  },
  { href: "/compromissos", rotulo: "Compromissos", ativo: (caminho: string) => caminho === "/compromissos" },
  { href: "/conta", rotulo: "Conta", ativo: (caminho: string) => ROTAS_DE_CONTA.includes(caminho) },
];

export function SiteHeader() {
  const caminho = usePathname();

  return (
    <header className="site">
      <div className="site__interno">
        <Link className="site__marca" href="/">
          <img
            className="site__simbolo"
            src="/studybuddy-simbolo.png"
            alt=""
            width={28}
            height={28}
          />
          StudyBuddy
        </Link>

        <div className="site__acoes">
          <nav className="site__nav" aria-label="Navegação principal">
            {LINKS.map((link) => (
              <Link
                key={link.href}
                href={link.href}
                className="site__link"
                aria-current={link.ativo(caminho) ? "page" : undefined}
              >
                {link.rotulo}
              </Link>
            ))}
          </nav>
          <TemaToggle />
        </div>
      </div>
    </header>
  );
}
