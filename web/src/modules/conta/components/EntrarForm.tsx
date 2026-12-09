"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { MODO } from "@/lib/modo";
import { destinoInterno } from "@/lib/destino";
import { guardarSessao } from "@/lib/sessao";
import { cadastrarNaJornada, entrarNaJornada, iniciarGoogle } from "@/modules/jornada/service";
import { mensagemErro } from "@/modules/jornada/useLeitura";

import { obterTermo } from "../service";
import type { Termo } from "../types";
import { guardarVoltaGoogle } from "../volta-google";

/** Entrar ou criar conta ([8.2]). Criar conta exige aceitar o termo, que vem da API ([8.3]). */
export function EntrarForm({ volta = "/onboarding" }: { volta?: string }) {
  const router = useRouter();
  const [modo, setModo] = useState<"entrar" | "criar">("entrar");
  const [email, setEmail] = useState("");
  const [senha, setSenha] = useState("");
  const [nome, setNome] = useState("");
  const [aceite, setAceite] = useState(false);
  const [termo, setTermo] = useState<Termo | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  useEffect(() => {
    if (modo === "criar" && !termo) obterTermo().then(setTermo).catch(() => setErro("Não consegui carregar o termo."));
  }, [modo, termo]);

  async function enviar(evento: React.FormEvent) {
    evento.preventDefault();
    setErro(null);
    setEnviando(true);
    try {
      if (modo === "criar") {
        if (!termo || !aceite) throw new Error("Para criar a conta, leia e aceite o termo.");
        await cadastrarNaJornada({ email, senha, nome, consentimento_lgpd: { aceito: true, versao_termo: termo.versao } });
      }
      const sessao = await entrarNaJornada({ email, senha });
      guardarSessao(sessao);
      const destino = destinoInterno(volta);
      router.replace(sessao.consentimento_lgpd_pendente
        ? `/auth/google/retorno?volta=${encodeURIComponent(destino)}`
        : destino);
    } catch (exc) {
      setErro(mensagemErro(exc));
    } finally {
      setEnviando(false);
    }
  }

  async function entrarComGoogle() {
    setErro(null);
    setEnviando(true);
    try {
      const { url_autorizacao } = await iniciarGoogle();
      guardarVoltaGoogle(volta);
      if (MODO === "mock") router.push(destinoInterno(url_autorizacao));
      else window.location.assign(url_autorizacao);
    } catch (erro) {
      setErro(mensagemErro(erro));
      setEnviando(false);
    }
  }

  return (
    <form className="formulario" onSubmit={enviar}>
      <div className="acoes">
        <button type="button" className={modo === "entrar" ? "botao botao--principal" : "botao"} onClick={() => setModo("entrar")}>
          Já tenho conta
        </button>
        <button type="button" className={modo === "criar" ? "botao botao--principal" : "botao"} onClick={() => setModo("criar")}>
          Criar conta
        </button>
      </div>

      {modo === "criar" ? (
        <label className="campo__etiqueta">
          Como quer ser chamado
          <input className="entrada" value={nome} onChange={(e) => setNome(e.target.value)} maxLength={120} required />
        </label>
      ) : null}
      <label className="campo__etiqueta">
        E-mail
        <input className="entrada" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
      </label>
      <label className="campo__etiqueta">
        Senha
        <input
          className="entrada"
          type="password"
          autoComplete={modo === "criar" ? "new-password" : "current-password"}
          minLength={modo === "criar" ? 8 : 1}
          maxLength={128}
          value={senha}
          onChange={(e) => setSenha(e.target.value)}
          required
        />
      </label>

      {modo === "criar" ? (
        <section aria-labelledby="titulo-termo">
          <h2 id="titulo-termo" className="plano__subtitulo">
            O que guardamos e por quê
          </h2>
          <div className="prosa texto-menor" style={{ whiteSpace: "pre-wrap" }}>
            {termo ? termo.texto : "Carregando o termo."}
          </div>
          <label className="campo__etiqueta">
            <span>
              <input type="checkbox" checked={aceite} onChange={(e) => setAceite(e.target.checked)} required /> Li e
              aceito o termo{termo ? ` (versão ${termo.versao})` : ""}.
            </span>
          </label>
        </section>
      ) : null}

      {erro ? (
        <p className="falha" role="alert">
          {erro}
        </p>
      ) : null}
      <button type="submit" className="botao botao--principal" disabled={enviando || (modo === "criar" && !aceite)}>
        {enviando ? "Enviando…" : modo === "criar" ? "Criar conta" : "Entrar"}
      </button>
      <button type="button" className="botao botao--secundario" onClick={entrarComGoogle} disabled={enviando}>
        Entrar com Google
      </button>
    </form>
  );
}
