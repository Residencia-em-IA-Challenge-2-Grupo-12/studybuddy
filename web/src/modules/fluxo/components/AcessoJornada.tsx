"use client";

import { usePathname } from "next/navigation";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import { api, ApiError } from "@/lib/api";
import type { CadastroIn, CadastroOut, LoginIn, PerfilProntidaoOut, SessaoOut } from "@/lib/contrato-jornada";
import { MODO } from "@/lib/modo";
import { guardarSessao, sessaoAtual, SESSAO_ENCERRADA } from "@/lib/sessao-jornada";
import { FluxoProvider } from "../FluxoProvider";
import { corpoJson } from "../service";
import { PASSOS } from "./PassoShell";

function EntradaJornada({ aoEntrar }: { aoEntrar: (sessao: SessaoOut) => void }) {
  const [cadastro, setCadastro] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function enviar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    const form = new FormData(evento.currentTarget);
    const login: LoginIn = { email: String(form.get("email")), senha: String(form.get("senha")) };
    if (cadastro && form.get("consentimento") !== "on") return;
    setErro(null);
    setEnviando(true);
    try {
      if (cadastro) {
        const entrada: CadastroIn = {
          ...login,
          nome: String(form.get("nome")),
          consentimento_lgpd: { aceito: true, versao_termo: "jornada-local-v1" },
        };
        await api<CadastroOut>("/api/v1/auth/cadastro", corpoJson(entrada));
      }
      const sessao = await api<SessaoOut>("/api/v1/auth/login", corpoJson(login));
      guardarSessao(sessao);
      aoEntrar(sessao);
    } catch (exc) {
      setErro(exc instanceof Error ? exc.message : "Não foi possível entrar na jornada.");
      setEnviando(false);
    }
  }

  return (
    <main className="pagina">
      <h1 className="fluxo__titulo">{cadastro ? "Crie sua conta" : "Entre na jornada"}</h1>
      <form className="formulario" onSubmit={enviar}>
        {cadastro && (
          <label className="campo__etiqueta">
            Nome
            <input className="entrada" name="nome" autoComplete="name" required />
          </label>
        )}
        <label className="campo__etiqueta">
          E-mail
          <input className="entrada" type="email" name="email" autoComplete="email" required />
        </label>
        <label className="campo__etiqueta">
          Senha
          <input className="entrada" name="senha" type="password" minLength={cadastro ? 8 : undefined} maxLength={128}
            autoComplete={cadastro ? "new-password" : "current-password"} required />
        </label>
        {cadastro && (
          <label className="texto-menor">
            <input name="consentimento" type="checkbox" required />
            {" "}Aceito o uso dos meus dados para manter meu perfil, materiais, check-ins e planos nesta jornada.
          </label>
        )}
        {erro && <p className="falha" role="alert">{erro}</p>}
        <div className="acoes">
          <button type="submit" className="botao botao--principal" disabled={enviando}>
            {cadastro ? "Criar conta e entrar" : "Entrar"}
          </button>
          <button type="button" className="botao botao--secundario" disabled={enviando}
            onClick={() => { setCadastro(!cadastro); setErro(null); }}>
            {cadastro ? "Já tenho conta" : "Criar conta"}
          </button>
        </div>
      </form>
    </main>
  );
}

function JornadaAutenticada({ children }: { children: ReactNode }) {
  const [sessao, setSessao] = useState<SessaoOut | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [saindo, setSaindo] = useState(false);
  const [erroSaida, setErroSaida] = useState<string | null>(null);

  useEffect(() => {
    let ativo = true;
    const encerrar = () => setSessao(null);
    window.addEventListener(SESSAO_ENCERRADA, encerrar);
    const atual = sessaoAtual();
    if (atual) {
      api<PerfilProntidaoOut>("/api/v1/eu")
        .then(() => { if (ativo) setSessao(atual); })
        .catch(() => { if (ativo && sessaoAtual()) setSessao(atual); })
        .finally(() => { if (ativo) setCarregando(false); });
    } else {
      setCarregando(false);
    }
    return () => {
      ativo = false;
      window.removeEventListener(SESSAO_ENCERRADA, encerrar);
    };
  }, []);

  async function sair() {
    if (saindo) return;
    setSaindo(true);
    setErroSaida(null);
    try {
      await api<void>("/api/v1/auth/sessao", { method: "DELETE" });
      guardarSessao(null);
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) guardarSessao(null);
      else setErroSaida(exc instanceof Error ? exc.message : "Não foi possível encerrar a sessão.");
    } finally {
      setSaindo(false);
    }
  }

  if (carregando) return <main className="pagina"><p role="status">Carregando a sessão.</p></main>;
  if (!sessao) return <EntradaJornada aoEntrar={setSessao} />;

  return (
    <FluxoProvider key={sessao.estudante_id} estudanteId={sessao.estudante_id}>
      {children}
      <footer className="pagina">
        {erroSaida && <p className="falha" role="alert">{erroSaida}</p>}
        <button type="button" className="botao botao--secundario" disabled={saindo} onClick={sair}>
          {saindo ? "Encerrando sessão…" : "Sair da conta"}
        </button>
      </footer>
    </FluxoProvider>
  );
}

export function AcessoJornada({ children }: { children: ReactNode }) {
  const caminho = usePathname();
  const jornada = caminho === "/upload" || PASSOS.some((passo) => passo.href === caminho);
  if (MODO === "real" && jornada) return <JornadaAutenticada>{children}</JornadaAutenticada>;
  return <FluxoProvider>{children}</FluxoProvider>;
}
