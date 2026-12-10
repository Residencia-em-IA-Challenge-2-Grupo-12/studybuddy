"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { ApiError } from "@/lib/api";
import { limparSessao } from "@/lib/sessao";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";

import { excluirConta, minhaConta, obterTermo, sair } from "../service";
import type { Conta, Termo } from "../types";

import "./conta.css";

export function ContaPainel() {
  const { limpar } = useFluxo();
  const [conta, setConta] = useState<Conta>();
  const [termo, setTermo] = useState<Termo>();
  const [carregando, setCarregando] = useState(true);
  const [carregandoTermo, setCarregandoTermo] = useState(false);
  const [erroTermo, setErroTermo] = useState<unknown>();
  const [erroConta, setErroConta] = useState<unknown>();
  const [erroSessao, setErroSessao] = useState<unknown>();
  const [erroExclusao, setErroExclusao] = useState<unknown>();
  const [acao, setAcao] = useState<"sair" | "excluir">();
  const [excluida, setExcluida] = useState(false);
  const dialogo = useRef<HTMLDialogElement>(null);
  const sucesso = useRef<HTMLElement>(null);

  async function carregarConta() {
    setCarregando(true);
    setErroConta(undefined);
    try {
      setConta(await minhaConta());
    } catch (falha) {
      setErroConta(falha);
    } finally {
      setCarregando(false);
    }
  }

  useEffect(() => { void carregarConta(); }, []);
  useEffect(() => { if (excluida) sucesso.current?.focus(); }, [excluida]);

  async function carregarTermo() {
    setCarregandoTermo(true);
    setErroTermo(undefined);
    try {
      setTermo(await obterTermo());
    } catch (falha) {
      setErroTermo(falha);
    } finally {
      setCarregandoTermo(false);
    }
  }

  async function encerrar() {
    if (acao) return;
    setErroSessao(undefined);
    setAcao("sair");
    try {
      await sair();
      limpar();
      window.location.replace("/entrar");
    } catch (falha) {
      setErroSessao(falha);
      setAcao(undefined);
    }
  }

  function encerrarLocalmente() {
    limparSessao();
    limpar();
    window.location.replace("/entrar");
  }

  async function excluir(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    if (acao) return;
    const senha = String(new FormData(evento.currentTarget).get("senha"));
    setErroExclusao(undefined);
    setAcao("excluir");
    try {
      await excluirConta(senha);
      limpar();
      dialogo.current?.close();
      setExcluida(true);
    } catch (falha) {
      setErroExclusao(falha);
    } finally {
      setAcao(undefined);
    }
  }

  if (excluida) {
    return (
      <section ref={sucesso} tabIndex={-1} className="conta-cartao">
        <h2>Conta excluída</h2>
        <p role="status">Sua conta e os dados vinculados foram apagados.</p>
        <Link href="/entrar">Voltar para entrar</Link>
      </section>
    );
  }

  const falhaSairRecuperavel = erroSessao instanceof ApiError ? erroSessao.recuperavel : Boolean(erroSessao);

  return (
    <>
      <section className="conta-cartao" aria-labelledby="conta-perfil" aria-busy={carregando}>
        <h2 id="conta-perfil">Perfil</h2>
        {carregando && !conta && <p role="status">Carregando dados da conta…</p>}
        {conta && (
          <div className="conta-perfil">
            <span className="conta-perfil__avatar" aria-hidden="true">{(conta.nome.trim() || conta.email).slice(0, 1).toLocaleUpperCase("pt-BR")}</span>
            <div>
              <strong>{conta.nome.trim() || "Estudante"}</strong>
              <p className="secundario">{conta.email}</p>
            </div>
          </div>
        )}
        {erroConta !== undefined && (
          <AvisoErro
            titulo={conta ? "Não foi possível atualizar os dados da conta" : "Não foi possível carregar sua conta"}
            erro={erroConta}
            mensagem="Não foi possível carregar sua conta. Tente novamente."
            tentarNovamente={() => { void carregarConta(); }}
            rotuloTentativa="Tentar carregar a conta"
            desabilitarTentativa={carregando}
          />
        )}
      </section>

      <section className="conta-cartao" aria-labelledby="conta-consentimento">
        <h2 id="conta-consentimento">Consentimento e dados</h2>
        {conta && <p>Termo aceito na versão <strong>{conta.termo_versao}</strong> em {new Date(conta.consentido_em).toLocaleDateString("pt-BR")}.</p>}
        <details className="conta-termo" onToggle={(evento) => {
          if (evento.currentTarget.open && !termo && !carregandoTermo && erroTermo === undefined) void carregarTermo();
        }}>
          <summary>Ler o termo de uso atual</summary>
          {termo ? <p className="conta-termo__texto">{termo.texto}</p> : erroTermo !== undefined ? (
            <AvisoErro
              titulo="Não foi possível carregar o termo de uso"
              erro={erroTermo}
              mensagem="Não foi possível carregar o termo de uso."
              tentarNovamente={() => { void carregarTermo(); }}
              rotuloTentativa="Tentar carregar o termo"
              desabilitarTentativa={carregandoTermo}
            />
          ) : <p role="status">Carregando o termo de uso…</p>}
        </details>
      </section>

      <section className="conta-cartao" aria-labelledby="conta-sessao">
        <h2 id="conta-sessao">Sessão</h2>
        {erroSessao !== undefined && (
          <AvisoErro
            titulo="Não foi possível encerrar a sessão no servidor"
            erro={erroSessao}
            mensagem="Não foi possível encerrar a sessão. Tente novamente."
            tentarNovamente={() => { void encerrar(); }}
            desabilitarTentativa={!!acao}
            acoes={falhaSairRecuperavel ? (
              <button type="button" className="botao" onClick={encerrarLocalmente}>
                Sair apenas neste navegador
              </button>
            ) : undefined}
          />
        )}
        <button type="button" className="botao" onClick={encerrar} disabled={!!acao}>
          {acao === "sair" ? "Saindo…" : "Sair"}
        </button>
      </section>

      <section className="conta-cartao conta-cartao--risco" aria-labelledby="conta-exclusao">
        <h2 id="conta-exclusao">Excluir conta e dados</h2>
        <p>Esta ação apaga sua conta, seus materiais, seu histórico e seu planejamento. A exclusão é permanente.</p>
        <button type="button" className="botao conta-botao-perigo" disabled={!conta || !!acao}
          onClick={() => dialogo.current?.showModal()}>Excluir conta e dados</button>
      </section>

      <dialog ref={dialogo} className="conta-dialogo" aria-labelledby="confirmar-exclusao"
        onCancel={(evento) => { if (acao === "excluir") evento.preventDefault(); }}
        onClose={() => {
          dialogo.current?.querySelector("form")?.reset();
          setErroExclusao(undefined);
        }}>
        <form className="conta-dialogo__corpo" onSubmit={excluir} aria-busy={acao === "excluir"}>
          <h2 id="confirmar-exclusao">Confirmar exclusão</h2>
          <p>Digite sua senha para excluir a conta e os dados vinculados.</p>
          <div className="conta-campo">
            <label htmlFor="senha-exclusao">Senha da conta</label>
            <input id="senha-exclusao" name="senha" className="entrada" type="password" autoComplete="current-password" maxLength={200} required />
          </div>
          {erroExclusao !== undefined && (
            <AvisoErro
              erro={erroExclusao}
              mensagem="Não foi possível concluir a exclusão. Tente novamente."
            />
          )}
          <div className="acoes">
            <button type="button" className="botao" disabled={!!acao} onClick={() => dialogo.current?.close()}>Cancelar</button>
            <button type="submit" className="botao conta-botao-perigo" disabled={!!acao}>
              {acao === "excluir" ? "Excluindo…" : "Confirmar exclusão"}
            </button>
          </div>
        </form>
      </dialog>
    </>
  );
}
