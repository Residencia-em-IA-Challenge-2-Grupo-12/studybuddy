"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import { ApiError } from "@/lib/api";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";

import { useSessao } from "../SessaoProvider";
import { atualizarPerfil } from "../service";
import type { AtualizarPerfilPayload } from "../types";

import "./conta.css";

function mensagemErroPerfil(erro: unknown): string {
  if (erro instanceof ApiError) {
    if (erro.status === 409) return "Este e-mail já está em uso por outra conta.";
    if (erro.status === 403) return "Senha atual incorreta. Nenhum dado foi alterado.";
    if (erro.status === 422) return "Verifique os campos preenchidos e tente novamente.";
  }
  return "Não foi possível salvar as alterações do perfil.";
}

export function EditarPerfilForm() {
  const { conta, carregando, erro: erroConta, atualizarConta, recarregar } = useSessao();

  const [nome, setNome] = useState("");
  const [email, setEmail] = useState("");
  const [inicializado, setInicializado] = useState(false);

  const [senhaAtual, setSenhaAtual] = useState("");
  const [novaSenha, setNovaSenha] = useState("");
  const [confirmarNovaSenha, setConfirmarNovaSenha] = useState("");
  const [verSenhas, setVerSenhas] = useState(false);

  const [salvando, setSalvando] = useState(false);
  const [erroValidacao, setErroValidacao] = useState<string | null>(null);
  const [erroApi, setErroApi] = useState<unknown>();
  const [sucesso, setSucesso] = useState<string | null>(null);

  useEffect(() => {
    if (!conta || inicializado) return;
    setNome(conta.nome);
    setEmail(conta.email);
    setInicializado(true);
  }, [conta, inicializado]);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    if (salvando) return;

    setErroValidacao(null);
    setErroApi(undefined);
    setSucesso(null);

    const emailLimpo = email.trim();
    const nomeLimpo = nome.trim();
    if (!emailLimpo || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(emailLimpo)) {
      setErroValidacao("Informe um endereço de e-mail válido.");
      return;
    }

    const querTrocarSenha = Boolean(senhaAtual || novaSenha || confirmarNovaSenha);
    if (querTrocarSenha) {
      if (!senhaAtual) {
        setErroValidacao("Informe sua senha atual para definir uma nova senha.");
        return;
      }
      if (novaSenha.length < 8) {
        setErroValidacao("A nova senha precisa ter pelo menos 8 caracteres.");
        return;
      }
      if (novaSenha !== confirmarNovaSenha) {
        setErroValidacao("A confirmação da nova senha não confere.");
        return;
      }
    }

    const payload: AtualizarPerfilPayload = {
      nome: nomeLimpo,
      email: emailLimpo,
    };
    if (querTrocarSenha) {
      payload.senha_atual = senhaAtual;
      payload.nova_senha = novaSenha;
    }

    setSalvando(true);
    try {
      const atualizada = await atualizarPerfil(payload);
      atualizarConta(atualizada);
      setNome(atualizada.nome);
      setEmail(atualizada.email);
      setSenhaAtual("");
      setNovaSenha("");
      setConfirmarNovaSenha("");
      setSucesso(
        querTrocarSenha
          ? "Perfil e senha atualizados com sucesso."
          : "Dados do perfil atualizados com sucesso.",
      );
    } catch (falha) {
      setErroApi(falha);
    } finally {
      setSalvando(false);
    }
  }

  return (
    <>
      <section className="conta-cartao" aria-labelledby="editar-perfil-titulo" aria-busy={carregando || salvando}>
        <h2 id="editar-perfil-titulo">Dados pessoais e senha</h2>

        {carregando && !conta && <p role="status">Carregando dados da conta…</p>}

        {erroConta !== undefined && !conta && (
          <AvisoErro
            titulo="Não foi possível carregar sua conta"
            erro={erroConta}
            mensagem="Tente novamente para editar seus dados."
            tentarNovamente={() => { void recarregar(); }}
            desabilitarTentativa={carregando}
          />
        )}

        <form className="conta-form-grid" onSubmit={(e) => { void enviar(e); }} noValidate>
          <label className="conta-campo">
            <span>Nome</span>
            <input
              className="entrada"
              type="text"
              autoComplete="name"
              maxLength={120}
              value={nome}
              onChange={(e) => setNome(e.target.value)}
              disabled={salvando}
            />
          </label>

          <label className="conta-campo">
            <span>E-mail</span>
            <input
              className="entrada"
              type="email"
              autoComplete="email"
              maxLength={254}
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              disabled={salvando}
            />
          </label>

          <hr className="conta-separador" />

          <p className="texto-menor secundario">
            Preencha os campos abaixo somente se quiser alterar sua senha.
          </p>

          <label className="conta-campo">
            <span>Senha atual</span>
            <div className="conta-senha">
              <input
                className="entrada"
                type={verSenhas ? "text" : "password"}
                autoComplete="current-password"
                maxLength={200}
                value={senhaAtual}
                onChange={(e) => setSenhaAtual(e.target.value)}
                disabled={salvando}
              />
              <button
                type="button"
                className="conta-senha__alternar"
                aria-pressed={verSenhas}
                onClick={() => setVerSenhas((atual) => !atual)}
              >
                {verSenhas ? "Ocultar" : "Mostrar"}
              </button>
            </div>
          </label>

          <label className="conta-campo">
            <span>Nova senha (mínimo 8 caracteres)</span>
            <input
              className="entrada"
              type={verSenhas ? "text" : "password"}
              autoComplete="new-password"
              minLength={8}
              maxLength={200}
              value={novaSenha}
              onChange={(e) => setNovaSenha(e.target.value)}
              disabled={salvando}
            />
          </label>

          <label className="conta-campo">
            <span>Confirmar nova senha</span>
            <input
              className="entrada"
              type={verSenhas ? "text" : "password"}
              autoComplete="new-password"
              minLength={8}
              maxLength={200}
              value={confirmarNovaSenha}
              onChange={(e) => setConfirmarNovaSenha(e.target.value)}
              disabled={salvando}
            />
          </label>

          {erroValidacao && (
            <div className="aviso" role="alert">
              <strong>Revise os dados</strong>
              <p>{erroValidacao}</p>
            </div>
          )}

          {erroApi !== undefined && (
            <AvisoErro
              titulo="Não foi possível atualizar o perfil"
              erro={erroApi}
              mensagem={mensagemErroPerfil(erroApi)}
            />
          )}

          {sucesso && (
            <p className="conta-sucesso" role="status">
              {sucesso}
            </p>
          )}

          <div className="acoes">
            <button type="submit" className="botao botao--principal" disabled={salvando}>
              {salvando ? "Salvando…" : "Salvar alterações"}
            </button>
            <Link className="botao" href="/conta">
              Voltar para conta
            </Link>
          </div>
        </form>
      </section>
    </>
  );
}
