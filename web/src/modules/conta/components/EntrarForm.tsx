"use client";

import { useEffect, useState } from "react";

import { ApiError } from "@/lib/api";

import { cadastrar, entrar, obterTermo } from "../service";
import type { Termo } from "../types";
import { sanitizarVolta } from "../volta";

/** Entrar ou criar conta ([8.2]). Criar conta exige aceitar o termo, que vem da API ([8.3]). */
export function EntrarForm({ volta = "/onboarding" }: { volta?: string }) {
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
        await cadastrar({ email, senha, nome, consentimento: true, termo_versao: termo.versao });
      } else {
        await entrar(email, senha);
      }
      window.location.assign(sanitizarVolta(volta, window.location.origin));
    } catch (exc) {
      setErro(exc instanceof ApiError || exc instanceof Error ? exc.message : "Não foi possível continuar.");
    } finally {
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
          <input className="entrada" value={nome} onChange={(e) => setNome(e.target.value)} maxLength={120} />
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
    </form>
  );
}
