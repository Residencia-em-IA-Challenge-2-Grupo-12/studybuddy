"use client";

import Link from "next/link";
import { useCallback, useState, type FormEvent } from "react";

import { ApiError } from "@/lib/api";
import type { PerfilProntidaoOut } from "@/lib/contrato-jornada";
import { guardarSessao, obterSessao } from "@/lib/sessao";
import { ConexaoAgenda, FeedbackPlano } from "@/modules/agenda/ConexaoAgenda";
import { Dialogo } from "@/modules/jornada/Dialogo";
import { hoje, segundaDaSemana } from "@/modules/jornada/datas";
import { apagarConta, atualizarConsentimentoLLM, exportarDados, obterPerfilDaJornada, obterPlano } from "@/modules/jornada/service";
import { mensagemErro, useLeitura } from "@/modules/jornada/useLeitura";

const VERSAO_CONSENTIMENTO_LLM = "llm-v1";

function salvarArquivo(dados: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(dados, null, 2)], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "studybuddy-meus-dados.json";
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Conta({ perfil, aoApagar }: { perfil: PerfilProntidaoOut; aoApagar: () => void }) {
  const semana = segundaDaSemana(hoje(perfil.perfil?.fuso_horario));
  const carregarPlano = useCallback(() => obterPlano(semana), [semana]);
  const plano = useLeitura(carregarPlano);
  const [consentido, setConsentido] = useState(perfil.consentimento_llm);
  const [preferenciaRegistrada, setPreferenciaRegistrada] = useState(
    () => !perfil.pendencias.some((p) => p.codigo === "CONSENTIMENTO_LLM"),
  );
  const [confirmacao, setConfirmacao] = useState("");
  const [dialogo, setDialogo] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState("");
  const [erroExclusao, setErroExclusao] = useState("");
  const [reauth, setReauth] = useState(false);
  const [feedback, setFeedback] = useState("");

  async function atualizar(acao: () => Promise<void>) {
    setOcupado(true);
    setErro("");
    setFeedback("");
    try {
      await acao();
    } catch (erro) {
      setErro(mensagemErro(erro));
    } finally {
      setOcupado(false);
    }
  }

  async function excluir(evento: FormEvent) {
    evento.preventDefault();
    if (confirmacao !== "EXCLUIR" || ocupado) return;
    setOcupado(true);
    setErroExclusao("");
    const token = obterSessao()?.token;
    try {
      await apagarConta();
      if (obterSessao()?.token !== token) return;
      aoApagar();
      try {
        const sufixo = token ? `.${perfil.estudante_id}` : "";
        localStorage.removeItem(`studybuddy.fluxo.v1${sufixo}`);
        localStorage.removeItem(`studybuddy.multimodal.acervo.v1${sufixo}`);
      } catch { /* O navegador pode bloquear a limpeza do cache local. */ }
      guardarSessao(null);
      window.location.replace("/entrar?excluida=1");
    } catch (erro) {
      setErroExclusao(mensagemErro(erro));
      setReauth(erro instanceof ApiError && (erro.status === 401 || erro.status === 403));
    } finally {
      setOcupado(false);
    }
  }

  return (
    <div className="pilha">
      <section className="cartao">
        <h2>Perfil</h2>
        <dl><dt>Nome</dt><dd>{perfil.nome}</dd><dt>E-mail</dt><dd>{perfil.email}</dd></dl>
        <Link href="/onboarding">Revisar rotina de estudos</Link>
      </section>
      <ConexaoAgenda />
      {plano.dados && <FeedbackPlano claim={plano.dados.reivindicacao_escrita} />}
      {plano.erro && <p className="falha" role="alert">{plano.erro}</p>}
      <section className="cartao">
        <h2>Dados e consentimento</h2>
        <div className="formulario">
          <label className="controle-check">
            <input type="checkbox" role="switch" checked={consentido} disabled={ocupado}
              onChange={async (e) => {
                const escolha = e.target.checked;
                await atualizar(async () => {
                  const salvo = await atualizarConsentimentoLLM({ consentido: escolha, versao_termo: VERSAO_CONSENTIMENTO_LLM });
                  setConsentido(salvo.consentido);
                  setPreferenciaRegistrada(true);
                  setFeedback("Preferência de uso de LLM registrada.");
                });
              }} />
            Permitir uso de LLM nas funções que pedem essa autorização
          </label>
          {!preferenciaRegistrada && (
            <button type="button" className="botao" disabled={ocupado} onClick={() => void atualizar(async () => {
              await atualizarConsentimentoLLM({ consentido: false, versao_termo: VERSAO_CONSENTIMENTO_LLM });
              setPreferenciaRegistrada(true);
              setFeedback("Preferência de uso de LLM registrada.");
            })}>Registrar preferência sem LLM</button>
          )}
          <button type="button" className="botao botao--secundario" disabled={ocupado}
            onClick={() => void atualizar(async () => {
              salvarArquivo(await exportarDados());
              setFeedback("Exportação dos seus dados iniciada.");
            })}>Exportar meus dados</button>
        </div>
        {erro && <p role="alert" className="falha">{erro}</p>}
        {feedback && <p role="status" className="aviso aviso--sucesso">{feedback}</p>}
      </section>
      <section className="cartao exclusao-conta">
        <h2>Excluir conta</h2>
        <p className="secundario">A exclusão apaga seu perfil e seus registros do StudyBuddy de forma definitiva.</p>
        <button type="button" className="botao" onClick={() => {
          setConfirmacao(""); setErroExclusao(""); setReauth(false); setDialogo(true);
        }}>Quero excluir minha conta</button>
      </section>
      {dialogo && (
        <Dialogo titulo="Confirmar exclusão da conta" fechar={() => setDialogo(false)}>
          <form className="formulario" onSubmit={excluir}>
            <label className="campo__etiqueta">Digite EXCLUIR para confirmar
              <input className="entrada" autoComplete="off" value={confirmacao} onChange={(e) => setConfirmacao(e.target.value)} required />
            </label>
            {erroExclusao && <p className="falha" role="alert">{erroExclusao}</p>}
            {reauth ? <Link href="/entrar?volta=%2Fconta" className="botao botao--principal">Entrar novamente para excluir</Link>
              : <button className="botao botao--principal" disabled={ocupado || confirmacao !== "EXCLUIR"}>
                {ocupado ? "Excluindo…" : "Excluir conta e dados"}
              </button>}
          </form>
        </Dialogo>
      )}
    </div>
  );
}

export function ContaPainel() {
  const { dados: perfil, erro, recarregar } = useLeitura(obterPerfilDaJornada);
  const [apagando, setApagando] = useState(false);
  if (apagando) return <p role="status">Conta excluída.</p>;
  if (erro) return <><p className="falha" role="alert">{erro}</p><button className="botao" onClick={recarregar}>Tentar novamente</button></>;
  return perfil ? <Conta perfil={perfil} aoApagar={() => setApagando(true)} /> : <p role="status">Carregando conta.</p>;
}
