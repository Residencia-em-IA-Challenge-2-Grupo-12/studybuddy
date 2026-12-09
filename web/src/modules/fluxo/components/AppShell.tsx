"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";

import { ApiError } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { guardarSessao, obterSessao } from "@/lib/sessao";
import { useSessao } from "@/lib/useSessao";
import { sairDaJornada } from "@/modules/jornada/service";
import { mensagemErro } from "@/modules/jornada/useLeitura";

const DESTINOS = [
  { href: "/", nome: "Hoje", icone: "⌂" },
  { href: "/plano", nome: "Planejamento", mobile: "Plano", icone: "▦" },
  { href: "/materiais", nome: "Materiais", icone: "▤" },
  { href: "/compromissos", nome: "Compromissos", mobile: "Agenda", icone: "◷" },
  { href: "/conta", nome: "Conta", icone: "◎" },
];

const ATALHOS = [
  { href: "/pesquisa", nome: "Pesquisa" },
  { href: "/onboarding", nome: "Onboarding" },
  { href: "/check-in", nome: "Check-in" },
];

function alternarTema() {
  const raiz = document.documentElement;
  const escuro = raiz.dataset.tema === "escuro" ||
    (!raiz.dataset.tema && window.matchMedia("(prefers-color-scheme: dark)").matches);
  const tema = escuro ? "claro" : "escuro";
  raiz.dataset.tema = tema;
  try { localStorage.setItem("studybuddy.tema", tema); } catch { /* Usa o tema nesta página. */ }
}

export function AppShell({ children }: { children: ReactNode }) {
  const caminho = usePathname();
  const sessao = useSessao();
  const [saindo, setSaindo] = useState(false);
  const [erro, setErro] = useState("");
  const entrada = `/entrar?volta=${encodeURIComponent(caminho === "/entrar" ? "/" : caminho)}`;

  async function sair() {
    const atual = obterSessao();
    if (!atual || saindo) return;
    setSaindo(true);
    setErro("");
    try {
      await sairDaJornada();
      if (obterSessao()?.token === atual.token) guardarSessao(null);
    } catch (falha) {
      if (falha instanceof ApiError && falha.status === 401) {
        if (obterSessao()?.token === atual.token) guardarSessao(null);
      } else {
        setErro(mensagemErro(falha));
      }
    } finally {
      setSaindo(false);
    }
  }

  return (
    <div className="aplicativo">
      <a className="pular" href="#conteudo">Pular para o conteúdo</a>
      <header className="barra-app">
        <Link href="/" className="marca-app" aria-label="StudyBuddy · Hoje">
          {/* O protótipo fornece as duas versões da marca como PNGs locais. */}
          {/* eslint-disable @next/next/no-img-element */}
          <img className="marca-clara" src="/marca/logo-horizontal-claro.png" alt="" width={166} height={44} />
          <img className="marca-escura" src="/marca/logo-horizontal-escuro.png" alt="" width={166} height={44} />
          {/* eslint-enable @next/next/no-img-element */}
        </Link>
        <nav className="nav-app" aria-label="Principal">
          {DESTINOS.map(({ href, nome, mobile, icone }) => (
            <Link key={href} href={href} aria-current={caminho === href ? "page" : undefined} aria-label={nome}>
              <span className="nav-app__icone" aria-hidden="true">{icone}</span>
              <span className={mobile ? "somente-desktop" : undefined}>{nome}</span>
              {mobile && <span className="somente-mobile">{mobile}</span>}
            </Link>
          ))}
        </nav>
        <details key={caminho} className="atalhos-app">
          <summary>Mais</summary>
          <nav aria-label="Outras páginas">
            {ATALHOS.map(({ href, nome }) => (
              <Link key={href} href={href} aria-current={caminho === href ? "page" : undefined}>{nome}</Link>
            ))}
          </nav>
        </details>
        <div className="sessao-app">
          {MODO === "mock" && <span className="texto-micro secundario modo-app">Modo demonstração</span>}
          <button type="button" onClick={alternarTema} className="botao botao--secundario" aria-label="Alternar tema claro ou escuro">
            <span className="marca-clara" aria-hidden="true">☾</span>
            <span className="marca-escura" aria-hidden="true">☀</span>
            <span className="somente-desktop"> Tema</span>
          </button>
          {sessao ? (
            <button type="button" className="botao botao--secundario" onClick={sair} disabled={saindo}>
              {saindo ? "Saindo…" : "Sair"}
            </button>
          ) : sessao === null && caminho !== "/entrar" && (
            <Link className="botao botao--secundario" href={entrada}>Entrar</Link>
          )}
        </div>
        {erro && <p className="falha" role="alert">{erro}</p>}
      </header>
      <div className="tela-app">{children}</div>
    </div>
  );
}
