"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { ApiError, ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";

import { useSessao } from "../SessaoProvider";
import {
  conectarCalendarPitConta,
  desconectarAgendaEscritaConta,
  iniciarOAuthAgendaEscritaConta,
  lerPreferenciasNotificacao,
  obterPlanoConfirmadoResumo,
  obterStatusAgendaConta,
  obterStatusAgendaEscritaConta,
  sair,
  salvarPreferenciasNotificacao,
} from "../service";
import type {
  AgendaEscritaStatus,
  AgendaStatusResumo,
  PlanoConfirmadoResumo,
  PreferenciasNotificacao,
} from "../types";

import "./conta.css";

type PermissaoNotificacao = NotificationPermission | "indisponivel";

function lerPermissaoNotificacao(): PermissaoNotificacao {
  if (typeof window === "undefined" || typeof Notification === "undefined") return "indisponivel";
  return Notification.permission;
}

export function ContaPainel() {
  const { limpar } = useFluxo();
  const { conta, iniciais, carregando, erro: erroConta, recarregar, encerrarLocal } = useSessao();

  const [plano, setPlano] = useState<PlanoConfirmadoResumo | null>(null);
  const [erroPlano, setErroPlano] = useState<unknown>();
  const [carregandoPlano, setCarregandoPlano] = useState(true);

  const [agenda, setAgenda] = useState<AgendaStatusResumo | null>(null);
  const [erroAgenda, setErroAgenda] = useState<unknown>();
  const [carregandoAgenda, setCarregandoAgenda] = useState(true);

  const [agendaEscrita, setAgendaEscrita] = useState<AgendaEscritaStatus | null>(null);
  const [erroAgendaEscrita, setErroAgendaEscrita] = useState<unknown>();
  const [acaoAgendaEscrita, setAcaoAgendaEscrita] = useState<"google" | "calendarpit" | "desconectar" | null>(null);
  const [avisoAgendaEscrita, setAvisoAgendaEscrita] = useState<string | null>(null);

  const [permissaoNotif, setPermissaoNotif] = useState<PermissaoNotificacao>("indisponivel");
  const [prefsNotif, setPrefsNotif] = useState<PreferenciasNotificacao>(() => lerPreferenciasNotificacao());
  const [avisoNotif, setAvisoNotif] = useState<string | null>(null);

  const [erroSessao, setErroSessao] = useState<unknown>();
  const [saindo, setSaindo] = useState(false);

  async function carregarResumo(signal?: AbortSignal) {
    setCarregandoPlano(true);
    setCarregandoAgenda(true);
    setErroPlano(undefined);
    setErroAgenda(undefined);
    setErroAgendaEscrita(undefined);

    const [resPlano, resAgenda, resEscrita] = await Promise.allSettled([
      obterPlanoConfirmadoResumo(signal),
      obterStatusAgendaConta(signal),
      obterStatusAgendaEscritaConta(signal),
    ]);
    if (signal?.aborted) return;

    if (resPlano.status === "fulfilled") {
      setPlano(resPlano.value);
    } else if (!ehCancelamento(resPlano.reason)) {
      setErroPlano(resPlano.reason);
    }
    setCarregandoPlano(false);

    if (resAgenda.status === "fulfilled") {
      setAgenda(resAgenda.value);
    } else if (!ehCancelamento(resAgenda.reason)) {
      setErroAgenda(resAgenda.reason);
    }
    if (resEscrita.status === "fulfilled") {
      setAgendaEscrita(resEscrita.value);
    } else if (!ehCancelamento(resEscrita.reason)) {
      setErroAgendaEscrita(resEscrita.reason);
    }
    setCarregandoAgenda(false);
  }

  useEffect(() => {
    setPermissaoNotif(lerPermissaoNotificacao());
    setPrefsNotif(lerPreferenciasNotificacao());
    const params = new URLSearchParams(window.location.search);
    const retornoEscrita = params.get("agenda_escrita");
    if (retornoEscrita === "conectada") {
      setAvisoAgendaEscrita("Agenda de escrita conectada com sucesso.");
    } else if (retornoEscrita === "negada") {
      setAvisoAgendaEscrita("A autorização de escrita no Google Calendar foi negada ou cancelada.");
    } else if (retornoEscrita === "falha") {
      setAvisoAgendaEscrita("Não foi possível concluir a autorização de escrita no Google Calendar.");
    }
    const controle = new AbortController();
    void carregarResumo(controle.signal);
    return () => controle.abort();
  }, []);

  async function conectarGoogleEscrita() {
    if (acaoAgendaEscrita) return;
    setAcaoAgendaEscrita("google");
    setErroAgendaEscrita(undefined);
    setAvisoAgendaEscrita(null);
    try {
      const autorizacao = await iniciarOAuthAgendaEscritaConta();
      if (!autorizacao.configurado || !autorizacao.url) {
        setAvisoAgendaEscrita(
          MODO === "mock"
            ? "Modo mock ativo: o fluxo OAuth de escrita opera apenas com a API real configurada."
            : "A autorização de escrita com o Google Calendar não está configurada neste ambiente.",
        );
        return;
      }
      const destino = new URL(autorizacao.url);
      if (destino.origin !== "https://accounts.google.com") {
        throw new Error("Origem de autorização inválida");
      }
      window.location.assign(destino.href);
    } catch (falha) {
      setErroAgendaEscrita(falha);
    } finally {
      setAcaoAgendaEscrita(null);
    }
  }

  async function conectarCalendarPit() {
    if (acaoAgendaEscrita) return;
    setAcaoAgendaEscrita("calendarpit");
    setErroAgendaEscrita(undefined);
    setAvisoAgendaEscrita(null);
    try {
      const atualizado = await conectarCalendarPitConta();
      setAgendaEscrita(atualizado);
      setAvisoAgendaEscrita("CalendarPit conectado para escrita na agenda.");
    } catch (falha) {
      setErroAgendaEscrita(falha);
    } finally {
      setAcaoAgendaEscrita(null);
    }
  }

  async function desconectarEscrita() {
    if (acaoAgendaEscrita) return;
    setAcaoAgendaEscrita("desconectar");
    setErroAgendaEscrita(undefined);
    setAvisoAgendaEscrita(null);
    try {
      await desconectarAgendaEscritaConta();
      setAgendaEscrita((atual) => ({
        escrita_conectada: false,
        provedor_escrita: "nenhum",
        calendarpit_disponivel: atual?.calendarpit_disponivel ?? false,
        calendar_id: "",
      }));
      setAvisoAgendaEscrita("Conexão de escrita da agenda removida.");
    } catch (falha) {
      setErroAgendaEscrita(falha);
    } finally {
      setAcaoAgendaEscrita(null);
    }
  }

  async function pedirPermissaoNotificacao() {
    if (typeof window === "undefined" || typeof Notification === "undefined") {
      setAvisoNotif("Este navegador não oferece suporte a notificações.");
      return;
    }
    try {
      const resultado = await Notification.requestPermission();
      setPermissaoNotif(resultado);
      setAvisoNotif(
        resultado === "granted"
          ? "Notificações ativadas neste navegador."
          : resultado === "denied"
            ? "Permissão negada no navegador. Você pode reativar nas configurações do site."
            : "Permissão ainda não decidida.",
      );
    } catch {
      setAvisoNotif("Não foi possível solicitar permissão de notificação.");
    }
  }

  function atualizarPreferencia(chave: keyof PreferenciasNotificacao, valor: boolean) {
    const proximo = { ...prefsNotif, [chave]: valor };
    setPrefsNotif(proximo);
    salvarPreferenciasNotificacao(proximo);
    setAvisoNotif("Preferências de notificação salvas neste navegador.");
  }

  async function encerrar() {
    if (saindo) return;
    setErroSessao(undefined);
    setSaindo(true);
    try {
      await sair();
      limpar();
      window.location.replace("/entrar");
    } catch (falha) {
      setErroSessao(falha);
      setSaindo(false);
    }
  }

  function encerrarLocalmente() {
    encerrarLocal();
    limpar();
    window.location.replace("/entrar");
  }

  const falhaSairRecuperavel = erroSessao instanceof ApiError ? erroSessao.recuperavel : Boolean(erroSessao);
  const consentimentoRevogado = conta?.consentimento_ativo === false;

  return (
    <>
      <section className="conta-cartao" aria-labelledby="conta-perfil" aria-busy={carregando}>
        <h2 id="conta-perfil">Perfil</h2>
        {carregando && !conta && <p role="status">Carregando dados da conta…</p>}
        {conta && (
          <div className="conta-perfil">
            <span className="conta-perfil__avatar" aria-hidden="true">{iniciais}</span>
            <div>
              <strong>{conta.nome.trim() || "Estudante"}</strong>
              <p className="secundario">{conta.email}</p>
            </div>
          </div>
        )}
        <div className="acoes">
          <Link className="botao" href="/conta/editar">Editar perfil e senha</Link>
          <Link className="botao" href="/conta/gerenciar">Consentimento LGPD e exclusão</Link>
        </div>
        {erroConta !== undefined && (
          <AvisoErro
            titulo={conta ? "Não foi possível atualizar os dados da conta" : "Não foi possível carregar sua conta"}
            erro={erroConta}
            mensagem="Não foi possível carregar sua conta. Tente novamente."
            tentarNovamente={() => { void recarregar(); }}
            rotuloTentativa="Tentar carregar a conta"
            desabilitarTentativa={carregando}
          />
        )}
      </section>

      <section className="conta-cartao" aria-labelledby="conta-plano" aria-busy={carregandoPlano}>
        <h2 id="conta-plano">Plano ativo</h2>
        {carregandoPlano ? (
          <p role="status">Carregando resumo do plano…</p>
        ) : erroPlano !== undefined ? (
          <AvisoErro
            titulo="Não foi possível carregar o plano confirmado"
            erro={erroPlano}
            mensagem="Tente novamente em instantes."
            tentarNovamente={() => { void carregarResumo(); }}
          />
        ) : plano ? (
          <>
            <p>
              Semana de <strong>{plano.semana_inicio}</strong> —{" "}
              <strong>{plano.proposta.blocos.length}</strong> bloco(s) confirmado(s) em{" "}
              {new Date(plano.confirmado_em).toLocaleDateString("pt-BR")}.
            </p>
            <Link className="botao" href="/plano">Abrir planejamento</Link>
          </>
        ) : (
          <>
            <p className="secundario">Nenhum plano semanal confirmado ainda.</p>
            <Link className="botao" href="/plano">Gerar meu plano</Link>
          </>
        )}
      </section>

      <section className="conta-cartao" aria-labelledby="conta-agenda" aria-busy={carregandoAgenda}>
        <h2 id="conta-agenda">Agenda e sincronização</h2>
        {carregandoAgenda ? (
          <p role="status">Verificando conexão da agenda…</p>
        ) : (
          <>
            {erroAgenda !== undefined ? (
              <AvisoErro
                titulo="Não foi possível consultar o status da agenda (somente leitura)"
                erro={erroAgenda}
                mensagem="Tente novamente em instantes."
                tentarNovamente={() => { void carregarResumo(); }}
              />
            ) : agenda?.conectada ? (
              <>
                <p>
                  Leitura conectada no Google Calendar (<code>{agenda.calendar_id}</code>).
                </p>
                <Link className="botao" href="/onboarding?passo=3">Gerenciar leitura no onboarding</Link>
              </>
            ) : (
              <>
                <p className="secundario">
                  Google Calendar (somente leitura) não conectado. Você pode conectar para importar compromissos ocupados.
                </p>
                <Link className="botao" href="/onboarding?passo=3">Conectar leitura no onboarding</Link>
              </>
            )}

            <hr className="conta-separador" />

            <h3>Escrita na agenda (opcional · ADR-0008)</h3>
            {erroAgendaEscrita !== undefined && (
              <AvisoErro
                titulo="Não foi possível atualizar a conexão de escrita da agenda"
                erro={erroAgendaEscrita}
                mensagem="Verifique a configuração ou tente novamente em instantes."
              />
            )}
            {avisoAgendaEscrita && (
              <p className="texto-menor" role="status">{avisoAgendaEscrita}</p>
            )}
            {agendaEscrita?.escrita_conectada ? (
              <>
                <p>
                  Escrita conectada via{" "}
                  <strong>
                    {agendaEscrita.provedor_escrita === "calendarpit" ? "CalendarPit" : "Google Calendar"}
                  </strong>
                  {agendaEscrita.calendar_id ? (
                    <>
                      {" "}(<code>{agendaEscrita.calendar_id}</code>)
                    </>
                  ) : null}
                  . A gravação só acontece quando você aprovar explicitamente ao confirmar um plano.
                </p>
                <button
                  type="button"
                  className="botao"
                  disabled={Boolean(acaoAgendaEscrita)}
                  onClick={() => { void desconectarEscrita(); }}
                >
                  {acaoAgendaEscrita === "desconectar" ? "Desconectando…" : "Desconectar escrita da agenda"}
                </button>
              </>
            ) : (
              <>
                <p className="secundario">
                  Nenhuma agenda autorizada para escrita. Quando conectada, você poderá optar por sincronizar blocos ao confirmar o plano.
                </p>
                <div className="acoes">
                  <button
                    type="button"
                    className="botao"
                    disabled={Boolean(acaoAgendaEscrita) || consentimentoRevogado}
                    onClick={() => { void conectarGoogleEscrita(); }}
                  >
                    {acaoAgendaEscrita === "google" ? "Abrindo autorização…" : "Conectar Google Calendar (escrita)"}
                  </button>
                  {agendaEscrita?.calendarpit_disponivel && (
                    <button
                      type="button"
                      className="botao"
                      disabled={Boolean(acaoAgendaEscrita) || consentimentoRevogado}
                      onClick={() => { void conectarCalendarPit(); }}
                    >
                      {acaoAgendaEscrita === "calendarpit" ? "Conectando CalendarPit…" : "Conectar CalendarPit"}
                    </button>
                  )}
                </div>
              </>
            )}
          </>
        )}
      </section>

      <section className="conta-cartao" aria-labelledby="conta-notificacoes">
        <h2 id="conta-notificacoes">Notificações</h2>
        <p className="texto-menor secundario">
          Permissão do navegador:{" "}
          <strong>
            {permissaoNotif === "granted"
              ? "Ativada"
              : permissaoNotif === "denied"
                ? "Bloqueada"
                : permissaoNotif === "default"
                  ? "Aguardando permissão"
                  : "Indisponível"}
          </strong>
        </p>
        {permissaoNotif !== "granted" && permissaoNotif !== "indisponivel" && (
          <button type="button" className="botao" onClick={() => { void pedirPermissaoNotificacao(); }}>
            Permitir notificações do navegador
          </button>
        )}
        <div className="conta-opcoes">
          <label className="conta-termo__aceite">
            <input
              type="checkbox"
              checked={prefsNotif.lembreteCheckin}
              onChange={(e) => atualizarPreferencia("lembreteCheckin", e.target.checked)}
            />
            <span>Lembrete diário de check-in</span>
          </label>
          <label className="conta-termo__aceite">
            <input
              type="checkbox"
              checked={prefsNotif.inicioBloco}
              onChange={(e) => atualizarPreferencia("inicioBloco", e.target.checked)}
            />
            <span>Aviso de início de bloco de estudo</span>
          </label>
          <label className="conta-termo__aceite">
            <input
              type="checkbox"
              checked={prefsNotif.revisaoSemanal}
              onChange={(e) => atualizarPreferencia("revisaoSemanal", e.target.checked)}
            />
            <span>Lembrete de revisão semanal</span>
          </label>
        </div>
        {avisoNotif && <p className="texto-menor secundario" role="status">{avisoNotif}</p>}
      </section>

      <section className="conta-cartao" aria-labelledby="conta-lgpd-resumo">
        <h2 id="conta-lgpd-resumo">Privacidade e LGPD</h2>
        {conta && (
          <p>
            {consentimentoRevogado ? (
              <>
                Consentimento revogado em{" "}
                <strong>
                  {conta.consentimento_revogado_em
                    ? new Date(conta.consentimento_revogado_em).toLocaleDateString("pt-BR")
                    : "data registrada"}
                </strong>
                . Novas gerações de plano ficam bloqueadas.
              </>
            ) : (
              <>
                Consentimento ativo na versão <strong>{conta.termo_versao}</strong> desde{" "}
                {new Date(conta.consentido_em).toLocaleDateString("pt-BR")}.
              </>
            )}
          </p>
        )}
        <Link className="botao" href="/conta/gerenciar">Gerenciar consentimento e exclusão</Link>
      </section>

      <section className="conta-cartao" aria-labelledby="conta-sessao">
        <h2 id="conta-sessao">Sessão</h2>
        {erroSessao !== undefined && (
          <AvisoErro
            titulo="Não foi possível encerrar a sessão no servidor"
            erro={erroSessao}
            mensagem="Não foi possível encerrar a sessão. Tente novamente."
            tentarNovamente={() => { void encerrar(); }}
            desabilitarTentativa={saindo}
            acoes={falhaSairRecuperavel ? (
              <button type="button" className="botao" onClick={encerrarLocalmente}>
                Sair apenas neste navegador
              </button>
            ) : undefined}
          />
        )}
        <button type="button" className="botao" onClick={() => { void encerrar(); }} disabled={saindo}>
          {saindo ? "Saindo…" : "Sair"}
        </button>
      </section>
    </>
  );
}
