"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { ApiError, consultarSaude, ehCancelamento } from "@/lib/api";
import { destinoInterno } from "@/lib/destino";
import { MODO } from "@/lib/modo";
import { consumirAvisoSessaoExpirada, temSessao } from "@/lib/sessao";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";

import { cadastrar, entrar, iniciarLoginGoogle, obterTermo } from "../service";
import type { Termo } from "../types";

import "./conta.css";

function Senha({ confirmar = false, cadastro }: { confirmar?: boolean; cadastro: boolean }) {
  const [visivel, setVisivel] = useState(false);
  const nome = confirmar ? "confirmar" : "senha";
  const rotulo = confirmar ? "Confirmar senha" : "Senha";
  return (
    <div className="conta-campo">
      <label htmlFor={nome}>{rotulo}</label>
      <div className="conta-senha">
        <input id={nome} name={nome} className="entrada" type={visivel ? "text" : "password"}
          autoComplete={cadastro ? "new-password" : "current-password"}
          minLength={cadastro ? 8 : 1} maxLength={200} required
          aria-describedby={cadastro && !confirmar ? "requisito-senha" : undefined} />
        <button type="button" className="conta-senha__alternar" aria-controls={nome}
          aria-label={confirmar ? "Visibilidade da confirmação da senha" : "Visibilidade da senha"} aria-pressed={visivel}
          onClick={() => setVisivel(!visivel)}>{visivel ? "Ocultar" : "Mostrar"}</button>
      </div>
      {cadastro && !confirmar && <p id="requisito-senha" className="texto-menor secundario">Use pelo menos 8 caracteres.</p>}
    </div>
  );
}

export function EntrarForm({ cadastro, volta }: { cadastro: boolean; volta: string | null }) {
  const [termo, setTermo] = useState<Termo>();
  const [erroTermo, setErroTermo] = useState<unknown>();
  const [erroConexao, setErroConexao] = useState<unknown>();
  const [verificandoConexao, setVerificandoConexao] = useState(false);
  const [sessaoExpirada, setSessaoExpirada] = useState(false);
  const [aceite, setAceite] = useState(false);
  const [erro, setErro] = useState<unknown>();
  const [enviando, setEnviando] = useState(false);
  const [entrandoGoogle, setEntrandoGoogle] = useState(false);
  const [erroGoogle, setErroGoogle] = useState<string>();
  const detalhes = useRef<HTMLDetailsElement>(null);
  const destino = destinoInterno(volta, "/hoje");
  const linkAlternar = cadastro
    ? volta
      ? `/entrar?volta=${encodeURIComponent(destino)}`
      : "/entrar"
    : volta
      ? `/cadastro?volta=${encodeURIComponent(destino)}`
      : "/cadastro";

  const router = useRouter();

  useEffect(() => {
    if (consumirAvisoSessaoExpirada()) setSessaoExpirada(true);
    // Quem já está dentro não precisa do formulário. Só ao abrir a página: depois do envio, quem navega é o formulário.
    else if (MODO === "real" && temSessao()) router.replace(destino);
    const motivo = new URLSearchParams(window.location.search).get("erro_google");
    if (motivo) setErroGoogle(motivo === "access_denied"
      ? "A autorização com Google foi cancelada."
      : "Não foi possível entrar com Google. Tente novamente.");
  }, []);

  async function entrarGoogle() {
    setErroGoogle(undefined);
    setEntrandoGoogle(true);
    try {
      await iniciarLoginGoogle();
    } catch (falha) {
      setErroGoogle(falha instanceof ApiError && falha.status === 503
        ? "Entrar com Google está indisponível no momento."
        : "Não foi possível iniciar o login com Google. Tente novamente.");
      setEntrandoGoogle(false);
    }
  }

  async function carregarTermo() {
    setErroTermo(undefined);
    try {
      setTermo(await obterTermo());
    } catch (falha) {
      if (!ehCancelamento(falha)) setErroTermo(falha);
    }
  }

  async function verificarConexao(signal?: AbortSignal) {
    if (MODO !== "real") return;
    setVerificandoConexao(true);
    try {
      await consultarSaude(signal);
      if (!signal?.aborted) setErroConexao(undefined);
    } catch (falha) {
      if (!signal?.aborted && !ehCancelamento(falha)) setErroConexao(falha);
    } finally {
      if (!signal?.aborted) setVerificandoConexao(false);
    }
  }

  useEffect(() => {
    if (cadastro) {
      void carregarTermo();
      return;
    }
    const controle = new AbortController();
    void verificarConexao(controle.signal);
    return () => controle.abort();
  }, [cadastro]);

  async function enviar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    if (enviando) return;
    setErro(undefined);
    const dados = new FormData(evento.currentTarget);
    const email = String(dados.get("email")).trim();
    const senha = String(dados.get("senha"));
    const nome = String(dados.get("nome") ?? "").trim();

    if (cadastro && !nome) {
      setErro("Informe seu nome.");
      (evento.currentTarget.elements.namedItem("nome") as HTMLInputElement).focus();
      return;
    }
    if (cadastro && senha !== dados.get("confirmar")) {
      setErro("As duas senhas precisam ser iguais.");
      (evento.currentTarget.elements.namedItem("confirmar") as HTMLInputElement).focus();
      return;
    }

    setEnviando(true);
    try {
      if (cadastro) {
        if (!termo || !aceite) {
          setErro("Leia e aceite o termo de uso para criar a conta.");
          return;
        }
        await cadastrar({ nome, email, senha, consentimento: true, termo_versao: termo.versao });
        setErroConexao(undefined);
        window.location.assign("/onboarding");
        return;
      }
      await entrar(email, senha);
      setErroConexao(undefined);
      window.location.assign(destino);
    } catch (falha) {
      setErro(falha);
      if (falha instanceof ApiError && falha.status > 0) setErroConexao(undefined);
      if (cadastro && termo && falha instanceof ApiError && falha.status === 409) {
        try {
          const atual = await obterTermo();
          if (atual.versao !== termo.versao) {
            setTermo(atual);
            setAceite(false);
            if (detalhes.current) detalhes.current.open = true;
          }
        } catch (falhaTermo) {
          setTermo(undefined);
          setAceite(false);
          setErroTermo(falhaTermo);
        }
      }
    } finally {
      setEnviando(false);
    }
  }

  return (
    <form className="acesso__form" onSubmit={enviar} aria-busy={enviando}>
      <header>
        <h1>{cadastro ? "Criar conta" : "Entrar"}</h1>
        <p className="secundario">{cadastro ? "Você ajusta sua rotina depois do cadastro." : "Continue de onde parou."}</p>
      </header>
      {sessaoExpirada && (
        <div className="aviso-servico" role="status">
          <strong>Sessão expirada</strong>
          <p className="texto-menor">Sua sessão anterior expirou ou foi encerrada. Entre novamente para continuar.</p>
        </div>
      )}
      {!cadastro && Boolean(erroConexao) && !erro && (
        <AvisoErro
          titulo="API indisponível"
          erro={erroConexao}
          mensagem="Não foi possível conectar ao servidor do StudyBuddy."
          tentarNovamente={() => { void verificarConexao(); }}
          rotuloTentativa={verificandoConexao ? "Verificando…" : "Verificar conexão"}
          desabilitarTentativa={verificandoConexao}
        />
      )}
      {cadastro && (
        <div className="conta-campo">
          <label htmlFor="nome">Nome</label>
          <input id="nome" name="nome" className="entrada" autoComplete="name" maxLength={120} required />
        </div>
      )}
      <div className="conta-campo">
        <label htmlFor="email">E-mail</label>
        <input id="email" name="email" className="entrada" type="email" autoComplete="email" maxLength={254} required />
      </div>
      <Senha cadastro={cadastro} />
      {cadastro && (
        <>
          <Senha cadastro confirmar />
          {termo ? (
            <div className="conta-termo">
              <label className="conta-termo__aceite">
                <input type="checkbox" checked={aceite} onChange={(evento) => setAceite(evento.target.checked)} required />
                <span>Li e aceito o termo de uso (versão {termo.versao}).</span>
              </label>
              <details ref={detalhes}>
                <summary>Ler o termo de uso</summary>
                <p className="conta-termo__texto">{termo.texto}</p>
              </details>
            </div>
          ) : erroTermo !== undefined ? (
            <AvisoErro
              titulo="Não foi possível carregar o termo de uso"
              erro={erroTermo}
              mensagem="Não foi possível carregar o termo de uso."
              tentarNovamente={() => { void carregarTermo(); }}
              rotuloTentativa="Tentar carregar o termo"
            />
          ) : <p role="status">Carregando o termo de uso…</p>}
        </>
      )}
      {erro !== undefined && (
        <AvisoErro
          erro={erro}
          mensagem={
            erro instanceof ApiError && erro.status === 401
              ? "E-mail ou senha incorretos."
              : erro instanceof ApiError && erro.status === 422
                ? "Revise os campos informados e tente novamente."
                : "Não foi possível concluir a solicitação. Tente novamente."
          }
        />
      )}
      <button className="botao botao--principal" type="submit" disabled={enviando || (cadastro && !termo)}>
        {enviando ? (cadastro ? "Criando conta…" : "Entrando…") : (cadastro ? "Criar conta" : "Entrar")}
      </button>
      {!cadastro && (
        <button className="botao" type="button" disabled={enviando || entrandoGoogle} onClick={() => void entrarGoogle()}>
          {entrandoGoogle ? "Abrindo Google…" : "Entrar com Google"}
        </button>
      )}
      {erroGoogle && <p role="alert">{erroGoogle}</p>}
      <p className="acesso__alternar">
        {cadastro ? "Já tem conta? " : "Ainda não tem conta? "}
        <Link href={linkAlternar}>{cadastro ? "Entrar" : "Criar uma conta"}</Link>
      </p>
    </form>
  );
}
