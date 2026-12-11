"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import { ApiError } from "@/lib/api";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";

import { useSessao } from "../SessaoProvider";
import { aceitarConsentimento, excluirConta, exportarDados, iniciarLoginGoogle, obterTermo, revogarConsentimento, sair } from "../service";
import type { Termo } from "../types";

import "./conta.css";

const PALAVRA_CONFIRMACAO = "EXCLUIR";

function mensagemErroExclusao(erro: unknown): string {
  if (erro instanceof ApiError && erro.status === 403) {
    return "Senha incorreta. A conta não foi excluída.";
  }
  return "Não foi possível excluir a conta. Tente novamente.";
}

export function GerenciarContaPainel() {
  const { limpar } = useFluxo();
  const { conta, carregando, erro: erroConta, atualizarConta, recarregar, encerrarLocal } = useSessao();

  const [exportando, setExportando] = useState(false);
  const [erroExportacao, setErroExportacao] = useState<unknown>();
  const [termo, setTermo] = useState<Termo | null>(null);
  const [erroTermo, setErroTermo] = useState<unknown>();

  const [confirmandoRevogacao, setConfirmandoRevogacao] = useState(false);
  const [revogando, setRevogando] = useState(false);
  const [erroRevogacao, setErroRevogacao] = useState<unknown>();
  const [sucessoRevogacao, setSucessoRevogacao] = useState<string | null>(null);

  const [confirmacaoTexto, setConfirmacaoTexto] = useState("");
  const [senha, setSenha] = useState("");
  const [verSenha, setVerSenha] = useState(false);
  const [excluindo, setExcluindo] = useState(false);
  const [erroValidacaoExclusao, setErroValidacaoExclusao] = useState<string | null>(null);
  const [reautenticando, setReautenticando] = useState(false);
  const [erroReautenticacao, setErroReautenticacao] = useState<unknown>();
  const [erroSaida, setErroSaida] = useState<unknown>();
  const usaSenha = conta?.tem_senha !== false;
  const [erroExclusao, setErroExclusao] = useState<unknown>();

  useEffect(() => {
    let ativo = true;
    obterTermo()
      .then((dados) => {
        if (ativo) setTermo(dados);
      })
      .catch((falha) => {
        if (ativo) setErroTermo(falha);
      });
    return () => {
      ativo = false;
    };
  }, []);

  async function alterarConsentimento(aceitar = false) {
    if (revogando) return;
    setErroRevogacao(undefined);
    setSucessoRevogacao(null);
    setRevogando(true);
    try {
      const atualizada = aceitar && termo ? await aceitarConsentimento(termo.versao) : await revogarConsentimento();
      atualizarConta(atualizada);
      setConfirmandoRevogacao(false);
      setSucessoRevogacao(
        aceitar ? "Consentimento LGPD ativo." : "Consentimento LGPD revogado. Novas gerações e ajustes de plano foram bloqueados.",
      );
    } catch (falha) {
      setErroRevogacao(falha);
    } finally {
      setRevogando(false);
    }
  }

  async function baixarExportacao() {
    setExportando(true);
    setErroExportacao(undefined);
    try {
      const dados = await exportarDados();
      const blob = new Blob([JSON.stringify(dados, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `studybuddy-dados-${new Date().toISOString().slice(0, 10)}.json`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (falha) {
      setErroExportacao(falha);
    } finally {
      setExportando(false);
    }
  }

  async function confirmarExclusao(e: FormEvent) {
    e.preventDefault();
    if (excluindo) return;

    setErroValidacaoExclusao(null);
    setErroExclusao(undefined);

    if (confirmacaoTexto.trim().toUpperCase() !== PALAVRA_CONFIRMACAO) {
      setErroValidacaoExclusao(`Digite ${PALAVRA_CONFIRMACAO} para confirmar a exclusão permanente.`);
      return;
    }
    if (usaSenha && !senha) {
      setErroValidacaoExclusao("Informe sua senha para confirmar a exclusão da conta.");
      return;
    }

    setExcluindo(true);
    try {
      await excluirConta(usaSenha ? senha : undefined);
      limpar();
      encerrarLocal();
      window.location.replace("/entrar");
    } catch (falha) {
      setErroExclusao(falha);
      setExcluindo(false);
    }
  }

  async function reautenticar() {
    setErroReautenticacao(undefined);
    setReautenticando(true);
    try {
      await iniciarLoginGoogle(true);
    } catch (falha) {
      setErroReautenticacao(falha);
      setReautenticando(false);
    }
  }

  async function encerrar() {
    try {
      await sair();
      limpar();
      encerrarLocal();
      window.location.replace("/entrar");
    } catch (falha) {
      setErroSaida(falha);
    }
  }

  const precisaReautenticar = !usaSenha && erroExclusao instanceof ApiError && erroExclusao.status === 403;
  const aguardandoConsentimento = conta?.lgpd_pendente && !conta.consentimento_revogado_em;
  const consentimentoRevogado = conta?.consentimento_ativo === false;
  const textoConfirmado = confirmacaoTexto.trim().toUpperCase() === PALAVRA_CONFIRMACAO;

  return (
    <>
      {conta?.lgpd_pendente && (
        <div className="acoes">
          <button className="botao" type="button" onClick={() => void encerrar()}>Sair</button>
          {erroSaida !== undefined && <AvisoErro erro={erroSaida} />}
        </div>
      )}
      <section className="conta-cartao" aria-labelledby="gerenciar-lgpd" aria-busy={carregando || revogando}>
        <h2 id="gerenciar-lgpd">Consentimento LGPD</h2>

        {carregando && !conta && <p role="status">Carregando situação do consentimento…</p>}

        {erroConta !== undefined && !conta && (
          <AvisoErro
            titulo="Não foi possível carregar sua conta"
            erro={erroConta}
            mensagem="Tente novamente em instantes."
            tentarNovamente={() => { void recarregar(); }}
            desabilitarTentativa={carregando}
          />
        )}

        {conta && (
          <p>
            {aguardandoConsentimento ? (
              <>Consentimento <strong>pendente</strong>. Leia e aceite o termo para acessar a jornada.</>
            ) : consentimentoRevogado ? (
              <>
                Consentimento <strong>revogado</strong>
                {conta.consentimento_revogado_em
                  ? ` em ${new Date(conta.consentimento_revogado_em).toLocaleDateString("pt-BR")}`
                  : ""}
                . Seus dados existentes permanecem disponíveis até você decidir excluir a conta, mas novas gerações e recálculos de plano ficam bloqueados.
              </>
            ) : (
              <>
                Consentimento <strong>ativo</strong> na versão <strong>{conta.termo_versao}</strong> desde{" "}
                {new Date(conta.consentido_em).toLocaleDateString("pt-BR")}. Ao revogar, o StudyBuddy deixa de gerar ou recalcular planos com seus dados.
              </>
            )}
          </p>
        )}

        {termo && (
          <details className="conta-termo">
            <summary>Ler termo de uso e privacidade ({termo.versao})</summary>
            <p className="conta-termo__texto">{termo.texto}</p>
          </details>
        )}

        {erroTermo !== undefined && (
          <p className="texto-menor secundario">Não foi possível carregar o texto completo do termo agora.</p>
        )}

        {erroRevogacao !== undefined && (
          <AvisoErro
            titulo="Não foi possível alterar o consentimento"
            erro={erroRevogacao}
            mensagem="Tente novamente em instantes."
          />
        )}

        {sucessoRevogacao && (
          <p className="conta-sucesso" role="status">
            {sucessoRevogacao}
          </p>
        )}

        <button type="button" className="botao" disabled={exportando || !conta} onClick={() => { void baixarExportacao(); }}>
          {exportando ? "Preparando exportação…" : "Exportar meus dados (LGPD)"}
        </button>
        {erroExportacao !== undefined && (
          <AvisoErro titulo="Não foi possível exportar seus dados" erro={erroExportacao} />
        )}

        {aguardandoConsentimento && (
          <Link className="botao" href="/auth/google/retorno">Ler e aceitar o termo LGPD</Link>
        )}

        {consentimentoRevogado && !aguardandoConsentimento && termo && (
          <button type="button" className="botao" disabled={revogando} onClick={() => { void alterarConsentimento(true); }}>
            Aceitar termo LGPD ({termo.versao})
          </button>
        )}

        {!consentimentoRevogado && (
          confirmandoRevogacao ? (
            <div className="conta-form-grid">
              <p className="texto-menor">
                Tem certeza que deseja revogar seu consentimento LGPD? Você ainda poderá consultar sua conta ou excluí-la, mas novas gerações de plano serão bloqueadas.
              </p>
              <div className="acoes">
                <button
                  type="button"
                  className="botao conta-botao-perigo"
                  disabled={revogando}
                  onClick={() => { void alterarConsentimento(); }}
                >
                  {revogando ? "Revogando…" : "Confirmar revogação"}
                </button>
                <button
                  type="button"
                  className="botao"
                  disabled={revogando}
                  onClick={() => setConfirmandoRevogacao(false)}
                >
                  Cancelar
                </button>
              </div>
            </div>
          ) : (
            <button
              type="button"
              className="botao conta-botao-perigo"
              disabled={revogando || !conta}
              onClick={() => setConfirmandoRevogacao(true)}
            >
              Revogar consentimento LGPD
            </button>
          )
        )}
      </section>

      <section className="conta-cartao conta-cartao--risco" aria-labelledby="gerenciar-excluir" aria-busy={excluindo}>
        <h2 id="gerenciar-excluir">Excluir conta e dados</h2>
        <p>
          Esta ação é permanente e apaga em uma única transação sua conta, perfil, materiais enviados, trechos indexados, planos, check-ins, metas, histórico, credencial da agenda e registros de auditoria.
        </p>

        <form className="conta-form-grid" onSubmit={(e) => { void confirmarExclusao(e); }} noValidate>
          <label className="conta-campo">
            <span>
              Digite <strong>{PALAVRA_CONFIRMACAO}</strong> para confirmar
            </span>
            <input
              className="entrada"
              type="text"
              autoComplete="off"
              placeholder={PALAVRA_CONFIRMACAO}
              value={confirmacaoTexto}
              onChange={(e) => setConfirmacaoTexto(e.target.value)}
              disabled={excluindo}
            />
          </label>

          {usaSenha && <label className="conta-campo">
            <span>Sua senha atual</span>
            <div className="conta-senha">
              <input
                className="entrada"
                type={verSenha ? "text" : "password"}
                autoComplete="current-password"
                maxLength={200}
                value={senha}
                onChange={(e) => setSenha(e.target.value)}
                disabled={excluindo}
              />
              <button
                type="button"
                className="conta-senha__alternar"
                aria-pressed={verSenha}
                onClick={() => setVerSenha((atual) => !atual)}
              >
                {verSenha ? "Ocultar" : "Mostrar"}
              </button>
            </div>
          </label>}

          {erroValidacaoExclusao && (
            <div className="aviso" role="alert">
              <strong>Confirmação necessária</strong>
              <p>{erroValidacaoExclusao}</p>
            </div>
          )}

          {erroExclusao !== undefined && (
            <AvisoErro
              titulo="Não foi possível excluir a conta"
              erro={erroExclusao}
              mensagem={precisaReautenticar ? "Entre com Google novamente para excluir sua conta." : mensagemErroExclusao(erroExclusao)}
            />
          )}

          {precisaReautenticar && (
            <button type="button" className="botao" disabled={reautenticando} onClick={() => void reautenticar()}>
              Reautenticar com Google
            </button>
          )}
          {erroReautenticacao !== undefined && <AvisoErro erro={erroReautenticacao} />}
          <div className="acoes">
            <button
              type="submit"
              className="botao conta-botao-perigo"
              disabled={!conta || excluindo || !textoConfirmado || (usaSenha && !senha)}
            >
              {excluindo ? "Excluindo conta…" : "Excluir conta permanentemente"}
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
