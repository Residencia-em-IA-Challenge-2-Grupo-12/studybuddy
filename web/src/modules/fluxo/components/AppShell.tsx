"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { urlEntrada } from "@/lib/destino";
import { MODO } from "@/lib/modo";
import { useSessao } from "@/modules/conta/SessaoProvider";

import { AvisoCheckin } from "./AvisoCheckin";
import { AvisoErro } from "./AvisoErro";

import "./app-shell.css";

const icones = {
  hoje: <path d="M3 10.5 12 3l9 7.5M5.5 9.5V20h13V9.5" />,
  plano: <><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M8 3v4m8-4v4M3 10h18M8 14h3m-3 3h6" /></>,
  materiais: <path d="M4 15V6a2 2 0 0 1 2-2h5l2 3h5a2 2 0 0 1 2 2v6m-8-4v8m-3.5-3.5L12 19l3.5-3.5" />,
  agenda: <><rect x="5" y="3" width="14" height="18" rx="2" /><path d="M9 7h6m-6 4h6m-6 4h4" /></>,
  assistente: <path d="M21 11.5a8.5 8.5 0 0 1-8.5 8.5H5l-2 2v-9a8.5 8.5 0 0 1 18-1.5ZM8 11h8m-8 3.5h5" />,
  bemEstar: <path d="M12 20s-7-4.5-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.5-7 10-7 10Z" />,
  lua: <path d="M20.9 13.35A9 9 0 1 1 10.65 3.1a7 7 0 0 0 10.25 10.25Z" />,
  sol: <><circle cx="12" cy="12" r="4" /><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5" /></>,
};

const destinos = [
  { nome: "Hoje", curto: "Hoje", icone: "hoje", href: "/hoje" },
  { nome: "Planejamento", curto: "Plano", icone: "plano", href: "/plano" },
  { nome: "Materiais", curto: "Materiais", icone: "materiais", href: "/materiais" },
  { nome: "Compromissos", curto: "Agenda", icone: "agenda", href: "/compromissos" },
  { nome: "Bem-estar", curto: "Bem-estar", icone: "bemEstar", href: "/bem-estar" },
  { nome: "Assistente", curto: "Assistente", icone: "assistente", href: "/assistente" },
] as const;

const atalhos = [
  { href: "/check-in", nome: "Check-in" },
  { href: "/onboarding", nome: "Onboarding" },
  { href: "/materiais#enviar", nome: "Enviar material" },
  { href: "/conta", nome: "Conta" },
];

function Icone({ nome }: { nome: keyof typeof icones }) {
  return <svg viewBox="0 0 24 24" aria-hidden="true">{icones[nome]}</svg>;
}

function alternarTema() {
  const raiz = document.documentElement;
  const escuro = raiz.dataset.tema === "escuro" ||
    (!raiz.dataset.tema && window.matchMedia("(prefers-color-scheme: dark)").matches);
  const tema = escuro ? "claro" : "escuro";
  raiz.dataset.tema = tema;
  try {
    localStorage.setItem("studybuddy.tema", tema);
  } catch {
    // O tema continua disponível nesta aba.
  }
}

function Tema() {
  return (
    <button type="button" className="shell__tema" onClick={alternarTema}>
      <span className="shell__claro">
        <Icone nome="lua" />
        <span className="sr-only">Ativar tema escuro</span>
      </span>
      <span className="shell__escuro">
        <Icone nome="sol" />
        <span className="sr-only">Ativar tema claro</span>
      </span>
    </button>
  );
}

function Marca({ publica }: { publica: boolean }) {
  return (
    <Link className="shell__marca" href={publica ? "/entrar" : "/hoje"} aria-label="StudyBuddy">
      <Image className="shell__claro" src="/marca/logo-horizontal-claro.png" alt="" width={185} height={46} unoptimized />
      <Image className="shell__escuro" src="/marca/logo-horizontal-escuro.png" alt="" width={185} height={46} unoptimized />
    </Link>
  );
}

function rotaAtiva(caminho: string, href: string): boolean {
  return caminho === href || caminho.startsWith(`${href}/`);
}

function Atalhos({ caminho }: { caminho: string }) {
  return (
    <nav aria-label="Jornada e conta">
      {atalhos.map(({ href, nome }) => (
        <Link key={href} href={href} aria-current={rotaAtiva(caminho, href) ? "page" : undefined}>{nome}</Link>
      ))}
    </nav>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const caminho = usePathname();
  const router = useRouter();
  const retornoGoogle = caminho === "/auth/google/retorno";
  const publica = caminho === "/entrar" || caminho === "/cadastro" || retornoGoogle;
  const { autenticado, conta, erro, iniciais, recarregar } = useSessao();
  const verificarSessao = !publica && MODO === "real";
  const redirecionar = verificarSessao && autenticado === false;
  const consentimentoPendente = conta?.lgpd_pendente === true && caminho !== "/conta/gerenciar" && !publica;

  useEffect(() => {
    if (redirecionar) {
      const { pathname, search, hash } = window.location;
      router.replace(urlEntrada(pathname + search + hash));
    }
  }, [caminho, redirecionar, router]);

  useEffect(() => {
    if (consentimentoPendente) router.replace("/auth/google/retorno");
  }, [consentimentoPendente, router]);

  return (
    <div className={publica ? "shell shell--publico" : "shell"}>
      <a className="shell__pular" href="#conteudo-principal">Pular para o conteúdo</a>
      <header className="shell__barra">
        <div className="shell__cabecalho">
          <Marca publica={publica} />
          <Tema />
        </div>
        {!publica && (
          <>
            <nav className="shell__nav" aria-label="Principal">
              {destinos.map((item) => (
                <Link key={item.nome} href={item.href} aria-current={rotaAtiva(caminho, item.href) ? "page" : undefined}>
                  <Icone nome={item.icone} />
                  <span className="shell__rotulo-longo">{item.nome}</span>
                  <span className="shell__rotulo-curto">{item.curto}</span>
                </Link>
              ))}
            </nav>
            <div className="shell__atalhos-desktop">
              <Atalhos caminho={caminho} />
              {conta && (
                <Link
                  href="/conta"
                  className="shell__estudante"
                  aria-current={rotaAtiva(caminho, "/conta") ? "page" : undefined}
                >
                  <span className="shell__avatar" aria-hidden="true">{iniciais}</span>
                  <span className="shell__estudante-dados">
                    <strong>{conta.nome.trim() || "Estudante"}</strong>
                    <span>{conta.email}</span>
                  </span>
                </Link>
              )}
            </div>
            <details
              key={caminho}
              className="shell__atalhos"
              data-ativo={atalhos.some(({ href }) => rotaAtiva(caminho, href)) || undefined}
            >
              <summary>Mais</summary>
              <Atalhos caminho={caminho} />
            </details>
          </>
        )}
      </header>
      <div id="conteudo-principal" tabIndex={-1} className="shell__conteudo">
        {MODO === "mock" && (
          <div className="pagina" style={{ paddingBottom: 0 }}>
            <div className="nota-processamento" role="status">
              <strong>Modo mock de desenvolvimento</strong>
              <p className="texto-menor secundario">
                Respostas simuladas com fixtures locais (<code>NEXT_PUBLIC_API_MODE=mock</code>), sem persistência na API.
              </p>
            </div>
          </div>
        )}
        {verificarSessao && autenticado !== true ? (
          <main className="pagina">
            <p role="status">{redirecionar ? "Entre para continuar." : "Verificando a sessão…"}</p>
          </main>
        ) : verificarSessao && !conta && caminho !== "/conta/gerenciar" ? (
          <main className="pagina">
            {erro !== undefined
              ? <AvisoErro erro={erro} tentarNovamente={() => void recarregar()} />
              : <p role="status">Verificando sua conta…</p>}
          </main>
        ) : consentimentoPendente ? (
          <main className="pagina"><p role="status">Abrindo o termo LGPD…</p></main>
        ) : (
          <>
            {!publica && <AvisoCheckin />}
            {children}
          </>
        )}
      </div>
    </div>
  );
}
