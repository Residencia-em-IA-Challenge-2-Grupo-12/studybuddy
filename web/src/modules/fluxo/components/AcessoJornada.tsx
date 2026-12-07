"use client";

import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import { ApiError } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { guardarSessao, sessaoAtual } from "@/lib/sessao";
import { useSessao } from "@/lib/useSessao";
import { obterTermo } from "@/modules/conta/service";
import type { Termo } from "@/modules/conta/types";
import { cadastrarNaJornada, entrarNaJornada, obterPerfilDaJornada, sairDaJornada } from "@/modules/jornada/service";

import { FluxoProvider } from "../FluxoProvider";

function EntradaJornada() {
  const [cadastro, setCadastro] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [termo, setTermo] = useState<Termo | null>(null);

  useEffect(() => {
    if (!cadastro) return;
    let ativo = true;
    obterTermo().then((dados) => { if (ativo) setTermo(dados); })
      .catch(() => { if (ativo) setErro("Não foi possível carregar o termo."); });
    return () => { ativo = false; };
  }, [cadastro]);

  async function enviar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    const form = new FormData(evento.currentTarget);
    const login = { email: String(form.get("email")), senha: String(form.get("senha")) };
    if (cadastro && (!termo || form.get("consentimento") !== "on")) return;
    setErro(null);
    setEnviando(true);
    try {
      if (cadastro && termo) {
        await cadastrarNaJornada({
          ...login,
          nome: String(form.get("nome")),
          consentimento_lgpd: { aceito: true, versao_termo: termo.versao },
        });
      }
      guardarSessao(await entrarNaJornada(login));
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
          <section aria-labelledby="termo-jornada">
            <h2 id="termo-jornada" className="plano__subtitulo">Termo de consentimento</h2>
            <div className="prosa texto-menor" style={{ whiteSpace: "pre-wrap" }}>
              {termo ? termo.texto : "Carregando o termo."}
            </div>
            <label className="texto-menor">
              <input name="consentimento" type="checkbox" disabled={!termo} required />
              {" "}Li e aceito o termo{termo ? ` (versão ${termo.versao})` : ""}.
            </label>
          </section>
        )}
        {erro && <p className="falha" role="alert">{erro}</p>}
        <div className="acoes">
          <button type="submit" className="botao botao--principal" disabled={enviando || (cadastro && !termo)}>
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
  const sessao = useSessao();
  const [saindo, setSaindo] = useState(false);
  const [erroSaida, setErroSaida] = useState<string | null>(null);

  useEffect(() => {
    if (sessao) void obterPerfilDaJornada().catch(() => {});
  }, [sessao]);

  async function sair() {
    if (!sessao || saindo) return;
    const { token } = sessao;
    setSaindo(true);
    setErroSaida(null);
    try {
      await sairDaJornada();
      if (sessaoAtual()?.token === token) guardarSessao(null);
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        if (sessaoAtual()?.token === token) guardarSessao(null);
      }
      else setErroSaida(exc instanceof Error ? exc.message : "Não foi possível encerrar a sessão.");
    } finally {
      setSaindo(false);
    }
  }

  if (sessao === undefined) return <main className="pagina"><p role="status">Carregando a sessão.</p></main>;
  if (!sessao) return <EntradaJornada />;

  return (
    <FluxoProvider>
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
  if (MODO === "real") return <JornadaAutenticada>{children}</JornadaAutenticada>;
  return <FluxoProvider>{children}</FluxoProvider>;
}
