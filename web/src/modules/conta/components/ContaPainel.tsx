"use client";

import { useEffect, useState } from "react";

import { ApiError } from "@/lib/api";

import { excluirConta, minhaConta, sair } from "../service";
import type { Conta } from "../types";

/** Minha conta ([8.3]): o consentimento dado, sair e excluir a conta com todos os dados. */
export function ContaPainel() {
  const [conta, setConta] = useState<Conta | null>(null);
  const [senha, setSenha] = useState("");
  const [confirmando, setConfirmando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [excluida, setExcluida] = useState(false);

  useEffect(() => {
    minhaConta().then(setConta).catch((exc) => setErro(exc instanceof Error ? exc.message : "Falha ao carregar."));
  }, []);

  async function excluir(evento: React.FormEvent) {
    evento.preventDefault();
    setErro(null);
    try {
      await excluirConta(senha);
      setExcluida(true);
    } catch (exc) {
      setErro(exc instanceof ApiError || exc instanceof Error ? exc.message : "Não foi possível excluir.");
    }
  }

  if (excluida) {
    return (
      <p role="status">
        Sua conta e todos os seus dados foram apagados: perfil, check-ins, materiais, compromissos, planos, a coleção
        dos seus arquivos e os registros técnicos ligados a você.{" "}
        <a href="/entrar">Voltar ao início</a>
      </p>
    );
  }

  return (
    <div className="formulario">
      {conta ? (
        <dl className="texto-menor">
          <dt>E-mail</dt>
          <dd>{conta.email}</dd>
          <dt>Termo aceito</dt>
          <dd>
            versão {conta.termo_versao}, em {new Date(conta.consentido_em).toLocaleString("pt-BR")}
          </dd>
        </dl>
      ) : null}

      <div className="acoes">
        <button
          type="button"
          className="botao"
          onClick={async () => {
            await sair();
            window.location.assign("/entrar");
          }}
        >
          Sair
        </button>
        <a className="botao" href="/entrar">
          Ver o termo
        </a>
      </div>

      <section aria-labelledby="titulo-excluir">
        <h2 id="titulo-excluir" className="plano__subtitulo">
          Excluir conta
        </h2>
        <p className="texto-menor secundario">
          Apaga na hora tudo o que o StudyBuddy guarda sobre você. Não dá para desfazer.
        </p>
        {confirmando ? (
          <form onSubmit={excluir} className="formulario">
            <label className="campo__etiqueta">
              Digite sua senha para confirmar
              <input className="entrada" type="password" autoComplete="current-password" value={senha} onChange={(e) => setSenha(e.target.value)} required />
            </label>
            <div className="acoes">
              <button type="submit" className="botao botao--principal">
                Excluir minha conta e meus dados
              </button>
              <button type="button" className="botao" onClick={() => setConfirmando(false)}>
                Cancelar
              </button>
            </div>
          </form>
        ) : (
          <button type="button" className="botao" onClick={() => setConfirmando(true)}>
            Quero excluir minha conta
          </button>
        )}
      </section>

      {erro ? (
        <p className="falha" role="alert">
          {erro}
        </p>
      ) : null}
    </div>
  );
}
