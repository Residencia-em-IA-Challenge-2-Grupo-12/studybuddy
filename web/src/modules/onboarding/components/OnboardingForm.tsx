"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { ApiError, ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { obterSessao } from "@/lib/sessao";
import { BloqueioError } from "@/lib/veredito";
import { useSessao } from "@/modules/conta/SessaoProvider";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { EstadoBloqueio, causaDoBloqueio } from "@/modules/fluxo/components/EstadoBloqueio";
import { carregarContexto } from "@/modules/fluxo/service";
import type { Cronotipo } from "@/modules/fluxo/types";

import {
  ESCOPO_GOOGLE_CALENDAR_LEITURA,
  atualizarPerfilOnboarding,
  consultarAgenda,
  consultarPerfil,
  desconectarAgenda,
  obterAutorizacao,
  type Agenda,
  type PerfilSalvo,
} from "../service";
import "./onboarding.css";

const cronotipos: { valor: Cronotipo; rotulo: string; descricao: string }[] = [
  { valor: "matutino", rotulo: "Matutino", descricao: "Tenho mais energia de manhã." },
  { valor: "vespertino", rotulo: "Vespertino", descricao: "Rendo melhor à tarde." },
  { valor: "noturno", rotulo: "Noturno", descricao: "Tenho mais foco à noite." },
];

const passos = ["Cronotipo", "Sono e rotina", "Google Calendar"];
const titulos = ["Quando você rende mais?", "Quando você dorme e come?", "Conecte seu Google Calendar"];
const padrao = {
  dormir: "22:00",
  acordar: "06:00",
  cafe: "07:00",
  almoco: "12:00",
  jantar: "19:00",
  inicio: "07:00",
  fim: "18:00",
  duracao: "60",
  incluirCafe: false,
};
type Horarios = typeof padrao;
type Rascunho = { cronotipo: Cronotipo; horarios: Horarios };
type RetornoOAuth = "conectado" | "negado" | "falha" | "indisponivel" | null;

function horaCurta(valor: string | null | undefined, fallback = ""): string {
  if (!valor) return fallback;
  return valor.length >= 5 ? valor.slice(0, 5) : valor;
}

function horariosSalvos(perfil: PerfilSalvo): Horarios {
  return {
    dormir: horaCurta(perfil.sono.inicio, padrao.dormir),
    acordar: horaCurta(perfil.sono.fim, padrao.acordar),
    cafe: horaCurta(perfil.refeicoes.cafe, ""),
    almoco: horaCurta(perfil.refeicoes.almoco, padrao.almoco),
    jantar: horaCurta(perfil.refeicoes.jantar, padrao.jantar),
    inicio: horaCurta(perfil.expediente_inicio, padrao.inicio),
    fim: horaCurta(perfil.expediente_fim, padrao.fim),
    duracao: String(perfil.refeicoes.duracao_min),
    incluirCafe: perfil.refeicoes.incluir_cafe,
  };
}

function chaveRascunho() {
  const sessao = obterSessao();
  return sessao ? `studybuddy.onboarding.oauth.v1.${sessao.estudante_id}` : null;
}

function recuperarRascunho(): Rascunho | null {
  const chave = chaveRascunho();
  if (!chave) return null;
  try {
    const bruto = sessionStorage.getItem(chave);
    if (!bruto) return null;
    const dados = JSON.parse(bruto) as Rascunho;
    return cronotipos.some(({ valor }) => valor === dados.cronotipo) &&
      Object.entries(padrao).every(([campo, valor]) => typeof dados.horarios?.[campo as keyof Horarios] === typeof valor)
      ? dados
      : null;
  } catch {
    return null;
  }
}

function limparRascunho() {
  const chave = chaveRascunho();
  try {
    if (chave) sessionStorage.removeItem(chave);
  } catch {
    // Armazenamento opcional.
  }
}

function segundos(hora: string) {
  const [h, m, s = 0] = hora.split(":").map(Number);
  return h * 3600 + m * 60 + s;
}

function duranteOSono(hora: string, dormir: string, acordar: string) {
  const [h, inicio, fim] = [hora, dormir, acordar].map(segundos);
  return inicio < fim ? h >= inicio && h < fim : h >= inicio || h < fim;
}

function lerRetornoOAuth(params: URLSearchParams): { passoInicial: number | null; retorno: RetornoOAuth } {
  const calendar = params.get("calendar");
  const agendaLegada = params.get("agenda");
  const passoParam = params.get("passo");

  let retorno: RetornoOAuth = null;
  if (calendar === "conectado" || agendaLegada === "conectada") {
    retorno = "conectado";
  } else if (calendar === "negado" || agendaLegada === "negada") {
    retorno = "negado";
  } else if (agendaLegada === "falha") {
    retorno = "falha";
  } else if (agendaLegada === "indisponivel") {
    retorno = "indisponivel";
  }

  if (passoParam === "3" || retorno !== null) {
    return { passoInicial: 2, retorno };
  }
  if (passoParam === "2") return { passoInicial: 1, retorno };
  if (passoParam === "1") return { passoInicial: 0, retorno };
  return { passoInicial: null, retorno };
}

const mensagensRetorno: Record<Exclude<RetornoOAuth, null | "conectado">, string> = {
  negado: "A permissão do Google Calendar foi negada ou cancelada. Você pode tentar novamente ou clicar em 'Agora não' para continuar.",
  falha: "Não foi possível confirmar a autorização do Google Calendar. Tente conectar novamente ou siga sem a agenda.",
  indisponivel: "O Google Calendar está indisponível no momento. Você pode concluir o onboarding sem conectar a agenda.",
};

export function OnboardingForm() {
  const router = useRouter();
  const { conta } = useSessao();
  const { definir } = useFluxo();
  const titulo = useRef<HTMLHeadingElement>(null);

  const [passo, setPasso] = useState(0);
  const [cronotipo, setCronotipo] = useState<Cronotipo>();
  const [horarios, setHorarios] = useState<Horarios>(padrao);
  const [perfilExistente, setPerfilExistente] = useState(false);
  const [nomeNoPerfil, setNomeNoPerfil] = useState<string>();

  const [carregando, setCarregando] = useState(true);
  const [tentativa, setTentativa] = useState(0);
  const [tentativaAgenda, setTentativaAgenda] = useState(0);
  const [erroPerfil, setErroPerfil] = useState<unknown>();
  const [preenchimentoManual, setPreenchimentoManual] = useState(false);

  const [agenda, setAgenda] = useState<Agenda>();
  const [oauthConfigurado, setOauthConfigurado] = useState<boolean>();
  const [agendaNoPerfil, setAgendaNoPerfil] = useState(false);
  const [consultandoAgenda, setConsultandoAgenda] = useState(false);
  const [acaoAgenda, setAcaoAgenda] = useState<"conectar" | "desconectar">();
  const [avisoAgenda, setAvisoAgenda] = useState("");
  const [erroAgenda, setErroAgenda] = useState<unknown>();
  const [retornoOAuth, setRetornoOAuth] = useState<RetornoOAuth>(null);

  const [salvandoPerfil, setSalvandoPerfil] = useState(false);
  const [perfilSalvoOk, setPerfilSalvoOk] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<unknown>();
  const [bloqueio, setBloqueio] = useState<BloqueioError>();

  useEffect(() => {
    const controle = new AbortController();
    const url = new URL(window.location.href);
    const { passoInicial, retorno } = lerRetornoOAuth(url.searchParams);
    const rascunho = retorno ? recuperarRascunho() : null;
    setRetornoOAuth(retorno);

    void (async () => {
      try {
        const [resPerfil, resAgenda] = await Promise.allSettled([
          consultarPerfil(controle.signal).catch((falha: unknown) => {
            if (falha instanceof ApiError && falha.status === 404) return undefined;
            throw falha;
          }),
          consultarAgenda(controle.signal),
        ]);
        if (controle.signal.aborted) return;

        if (resPerfil.status === "rejected") {
          throw resPerfil.reason;
        }
        const perfil = resPerfil.value;
        const estadoAgenda = resAgenda.status === "fulfilled" ? resAgenda.value : undefined;

        if (estadoAgenda) {
          setAgenda(estadoAgenda);
        } else if (resAgenda.status === "rejected" && !ehCancelamento(resAgenda.reason)) {
          setErroAgenda(resAgenda.reason);
        }

        if (perfil) {
          setPerfilExistente(true);
          setNomeNoPerfil(perfil.nome);
          setAgendaNoPerfil(perfil.agenda_conectada);
        }

        if (rascunho) {
          setCronotipo(rascunho.cronotipo);
          setHorarios(rascunho.horarios);
          limparRascunho();
        } else if (perfil && !preenchimentoManual) {
          setCronotipo(perfil.cronotipo);
          setHorarios(horariosSalvos(perfil));
        }

        if (passoInicial !== null) {
          setPasso(passoInicial);
        }

        if (retorno === "conectado") {
          if (estadoAgenda?.conectada) {
            setAvisoAgenda("Google Calendar conectado em modo somente leitura.");
          } else if (estadoAgenda) {
            setAvisoAgenda("A autorização terminou, mas a API ainda informa que a agenda está desconectada.");
          }
        } else if (retorno) {
          setAvisoAgenda(mensagensRetorno[retorno]);
        }

        setErroPerfil(undefined);
        setPreenchimentoManual(false);
      } catch (falha) {
        if (!controle.signal.aborted && !ehCancelamento(falha)) setErroPerfil(falha);
      } finally {
        if (!controle.signal.aborted) setCarregando(false);
      }
    })();

    return () => controle.abort();
  }, [tentativa]);

  useEffect(() => {
    if (passo !== 2) return;
    const controle = new AbortController();
    setConsultandoAgenda(true);
    setErroAgenda(undefined);

    Promise.all([
      consultarAgenda(controle.signal),
      obterAutorizacao(controle.signal, conta?.email),
    ])
      .then(([estado, autorizacao]) => {
        if (controle.signal.aborted) return;
        setAgenda(estado);
        const escopoValido = !autorizacao.escopo || autorizacao.escopo === ESCOPO_GOOGLE_CALENDAR_LEITURA;
        setOauthConfigurado(autorizacao.configurado && Boolean(autorizacao.url) && escopoValido);
        if (retornoOAuth === "conectado") {
          setAvisoAgenda(
            estado.conectada
              ? "Google Calendar conectado em modo somente leitura."
              : "A autorização terminou, mas a API ainda informa que a agenda está desconectada.",
          );
        }
      })
      .catch((falha: unknown) => {
        if (!controle.signal.aborted && !ehCancelamento(falha)) setErroAgenda(falha);
      })
      .finally(() => {
        if (!controle.signal.aborted) setConsultandoAgenda(false);
      });

    return () => controle.abort();
  }, [passo, tentativaAgenda, conta?.email, retornoOAuth]);

  useEffect(() => {
    if (passo > 0) titulo.current?.focus();
  }, [passo]);

  function atualizar<C extends keyof Horarios>(campo: C, valor: Horarios[C]) {
    setHorarios((atuais) => ({ ...atuais, [campo]: valor }));
    setErro(undefined);
  }

  function navegar(destino: number) {
    setErro(undefined);
    setBloqueio(undefined);
    setPasso(destino);
    if (destino === 0) titulo.current?.focus();
  }

  function irParaHoje() {
    limparRascunho();
    router.push("/hoje");
  }

  function montarPayloadPerfil(cronotipoAtual: Cronotipo) {
    return {
      nome: (conta?.nome.trim() || nomeNoPerfil?.trim() || "Estudante"),
      cronotipo: cronotipoAtual,
      sono: { inicio: horarios.dormir, fim: horarios.acordar },
      refeicoes: {
        cafe: horarios.cafe || null,
        almoco: horarios.almoco,
        jantar: horarios.jantar,
        duracao_min: Number(horarios.duracao),
        incluir_cafe: horarios.incluirCafe,
      },
      expediente_inicio: horarios.inicio,
      expediente_fim: horarios.fim,
      agendaConectada: agenda?.conectada ?? agendaNoPerfil,
    };
  }

  async function conectar() {
    if (acaoAgenda) return;
    setAcaoAgenda("conectar");
    setErroAgenda(undefined);
    setAvisoAgenda("");
    try {
      const autorizacao = await obterAutorizacao(undefined, conta?.email);
      if (!autorizacao.configurado || !autorizacao.url) {
        setOauthConfigurado(false);
        setAvisoAgenda(
          "A integração OAuth do Google Calendar não está configurada neste ambiente local. Você pode seguir clicando em 'Agora não'.",
        );
        return;
      }
      if (autorizacao.escopo && autorizacao.escopo !== ESCOPO_GOOGLE_CALENDAR_LEITURA) {
        throw new Error("Escopo OAuth fora da política somente leitura");
      }
      const destino = new URL(autorizacao.url);
      if (destino.origin !== "https://accounts.google.com") {
        throw new Error("Origem de autorização inválida");
      }
      if (cronotipo) {
        const chave = chaveRascunho();
        if (chave) {
          try {
            sessionStorage.setItem(chave, JSON.stringify({ cronotipo, horarios }));
          } catch {
            // Rascunho local opcional; o perfil já foi persistido na API.
          }
        }
      }
      window.location.assign(destino.href);
    } catch (falha) {
      setErroAgenda(
        falha instanceof ApiError
          ? falha
          : "Não foi possível iniciar a autorização do Google Calendar. Tente novamente ou continue sem ele.",
      );
    } finally {
      setAcaoAgenda(undefined);
    }
  }

  async function desconectar() {
    if (acaoAgenda) return;
    setAcaoAgenda("desconectar");
    setErroAgenda(undefined);
    setAvisoAgenda("");
    try {
      await desconectarAgenda();
      setAgendaNoPerfil(false);
      setAgenda({
        conectada: false,
        modo: "somente_leitura",
        escopo: ESCOPO_GOOGLE_CALENDAR_LEITURA,
        calendar_id: "primary",
        origem: "nenhuma",
      });
      setAvisoAgenda("Google Calendar desconectado.");
    } catch (falha) {
      setErroAgenda(falha);
    } finally {
      setAcaoAgenda(undefined);
    }
  }

  async function avancar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    if (!cronotipo) {
      setErro("Escolha seu cronotipo para continuar.");
      return;
    }
    if (passo === 0) return navegar(1);

    if (passo === 1) {
      if (segundos(horarios.dormir) === segundos(horarios.acordar)) {
        setErro("Os horários de dormir e acordar precisam ser diferentes.");
        return;
      }
      if (segundos(horarios.inicio) >= segundos(horarios.fim)) {
        setErro("O início do expediente deve ser anterior ao fim.");
        return;
      }
      const refeicoes = [
        { nome: "almoço", hora: horarios.almoco }, { nome: "jantar", hora: horarios.jantar },
        ...(horarios.incluirCafe && horarios.cafe ? [{ nome: "café", hora: horarios.cafe }] : []),
      ];
      const noSono = refeicoes.find(({ hora }) => duranteOSono(hora, horarios.dormir, horarios.acordar));
      if (noSono) {
        setErro(`O horário do ${noSono.nome} cai dentro do seu horário de sono.`);
        return;
      }
      if (salvandoPerfil) return;

      setSalvandoPerfil(true);
      setErro(undefined);
      setBloqueio(undefined);
      const payload = montarPayloadPerfil(cronotipo);
      try {
        if (perfilExistente) {
          const salvo = await atualizarPerfilOnboarding(payload);
          setNomeNoPerfil(salvo.nome);
          setAgendaNoPerfil(salvo.agenda_conectada);
        } else {
          const contexto = await carregarContexto(payload);
          definir({ contexto, checkin: null, escalas: null, materiais: null });
          setPerfilExistente(true);
        }
        setPerfilSalvoOk(true);
        navegar(2);
      } catch (falha) {
        if (falha instanceof BloqueioError) setBloqueio(falha);
        else setErro(falha);
      } finally {
        setSalvandoPerfil(false);
      }
      return;
    }

    if (enviando || acaoAgenda || consultandoAgenda) return;
    setEnviando(true);
    setErro(undefined);
    setBloqueio(undefined);
    try {
      const contexto = await carregarContexto(montarPayloadPerfil(cronotipo));
      definir({ contexto, checkin: null, escalas: null, materiais: null });
      irParaHoje();
    } catch (falha) {
      if (falha instanceof BloqueioError) setBloqueio(falha);
      else setErro(falha);
      setEnviando(false);
    }
  }

  if (carregando) return <p role="status">Carregando seu perfil…</p>;
  if (erroPerfil !== undefined && !preenchimentoManual) {
    return (
      <div className="onboarding__cartao">
        <AvisoErro
          titulo="Não foi possível carregar seu perfil salvo"
          erro={erroPerfil}
          mensagem="Não foi possível carregar o perfil. Tente novamente."
          tentarNovamente={() => {
            setCarregando(true);
            setTentativa((atual) => atual + 1);
          }}
          acoes={
            <div className="acoes">
              <button className="botao" type="button" onClick={() => setPreenchimentoManual(true)}>
                Preencher horários manualmente
              </button>
              <button className="botao" type="button" onClick={irParaHoje}>
                Pular por agora
              </button>
            </div>
          }
        />
      </div>
    );
  }

  function campoHora(campo: Exclude<keyof Horarios, "incluirCafe" | "duracao">, rotulo: string, obrigatorio = true) {
    return (
      <label className="campo__etiqueta">
        {rotulo}
        <input
          className="entrada"
          type="time"
          required={obrigatorio}
          value={horarios[campo]}
          onChange={(evento) => atualizar(campo, evento.target.value)}
        />
      </label>
    );
  }

  const ocupado = salvandoPerfil || enviando || Boolean(acaoAgenda);

  return (
    <form className="onboarding" onSubmit={(e) => { void avancar(e); }}>
      {erroPerfil !== undefined && preenchimentoManual && (
        <AvisoErro
          titulo="Perfil anterior indisponível para consulta"
          erro={erroPerfil}
          mensagem="Você pode preencher os horários abaixo; para salvar no passo 2, a conexão com a API precisará estar ativa."
          tentarNovamente={() => {
            setCarregando(true);
            setTentativa((atual) => atual + 1);
          }}
          rotuloTentativa="Tentar carregar perfil salvo"
        />
      )}

      <div>
        <p className="onboarding__etapa">
          Passo {passo + 1} de 3 · {passos[passo]}
        </p>
        <progress className="onboarding__progresso" aria-label="Progresso do onboarding" max={3} value={passo + 1} />
      </div>

      <h2 ref={titulo} tabIndex={-1}>
        {titulos[passo]}
      </h2>

      {passo === 0 && (
        <fieldset className="onboarding__opcoes">
          <legend className="sr-only">Cronotipo</legend>
          {cronotipos.map(({ valor, rotulo, descricao }) => (
            <label className="onboarding__cartao onboarding__opcao" key={valor}>
              <input
                name="cronotipo"
                type="radio"
                checked={cronotipo === valor}
                onChange={() => {
                  setCronotipo(valor);
                  setErro(undefined);
                }}
                required
              />
              <span>
                <strong>{rotulo}</strong>
                <span className="secundario">{descricao}</span>
              </span>
            </label>
          ))}
        </fieldset>
      )}

      {passo === 1 && (
        <div className="onboarding__rotina">
          <fieldset className="onboarding__cartao onboarding__campos">
            <legend>Sono</legend>
            {campoHora("dormir", "Dormir")}
            {campoHora("acordar", "Acordar")}
          </fieldset>
          <fieldset className="onboarding__cartao onboarding__campos">
            <legend>Refeições</legend>
            {campoHora("cafe", "Café da manhã", horarios.incluirCafe)}
            {campoHora("almoco", "Almoço")}
            {campoHora("jantar", "Jantar")}
            <label className="campo__etiqueta">
              Duração da refeição (min)
              <input
                className="entrada"
                type="number"
                min={15}
                max={180}
                required
                value={horarios.duracao}
                onChange={(evento) => atualizar("duracao", evento.target.value)}
              />
            </label>
            <label className="onboarding__cafe">
              <input
                type="checkbox"
                checked={horarios.incluirCafe}
                onChange={(evento) => atualizar("incluirCafe", evento.target.checked)}
              />
              Reservar tempo para o café da manhã no plano
            </label>
          </fieldset>
          <fieldset className="onboarding__cartao onboarding__campos">
            <legend>Expediente</legend>
            {campoHora("inicio", "Início do expediente")}
            {campoHora("fim", "Fim do expediente")}
          </fieldset>
        </div>
      )}

      {passo === 2 && (
        <section className="onboarding__cartao" aria-label="Estado do Google Calendar" aria-busy={consultandoAgenda}>
          {perfilSalvoOk && (
            <p className="onboarding__sucesso" role="status">
              Perfil circadiano salvo. Agora você pode conectar o Google Calendar ou seguir direto para Hoje.
            </p>
          )}

          <strong>Acesso somente leitura (<code>calendar.readonly</code>)</strong>
          <p className="secundario">
            A conexão é opcional. O StudyBuddy lê seus eventos apenas para evitar conflitos de horário e nunca cria ou edita eventos na sua agenda.
          </p>

          {MODO === "mock" ? (
            <div className="aviso-servico" role="status">
              <strong>Modo mock ativo</strong>
              <p className="texto-menor">
                A autorização OAuth do Google Calendar opera apenas com a API real configurada. Clique em &ldquo;Agora não&rdquo; para continuar.
              </p>
            </div>
          ) : consultandoAgenda ? (
            <p role="status">Consultando status do Google Calendar…</p>
          ) : agenda?.conectada ? (
            <p role="status">
              Google Calendar conectado em modo somente leitura
              {agenda.calendar_id ? (
                <>
                  {" "}
                  (<code>{agenda.calendar_id}</code>)
                </>
              ) : null}
              .
            </p>
          ) : agenda && oauthConfigurado !== false ? (
            <p role="status">Nenhuma agenda conectada.</p>
          ) : null}

          {avisoAgenda && <p role="status">{avisoAgenda}</p>}

          {MODO === "real" && !consultandoAgenda && oauthConfigurado === false && !agenda?.conectada && (
            <div className="aviso-servico" role="status">
              <strong>Integração não configurada neste ambiente</strong>
              <p className="texto-menor">
                O servidor retornou <code>configurado: false</code> para o OAuth do Google Calendar. Você pode continuar normalmente clicando em &ldquo;Agora não&rdquo;.
              </p>
            </div>
          )}

          {erroAgenda !== undefined && (
            <AvisoErro
              titulo="Não foi possível consultar o Google Calendar"
              erro={erroAgenda}
              mensagem="Não foi possível consultar o estado do Google Calendar."
              tentarNovamente={() => setTentativaAgenda((n) => n + 1)}
              rotuloTentativa="Tentar consultar novamente"
              desabilitarTentativa={consultandoAgenda || Boolean(acaoAgenda)}
            />
          )}

          {MODO === "real" && !consultandoAgenda && (
            agenda?.conectada ? (
              agenda.origem === "banco" ? (
                <button
                  className="botao"
                  type="button"
                  disabled={ocupado}
                  onClick={() => { void desconectar(); }}
                >
                  {acaoAgenda === "desconectar" ? "Desconectando…" : "Desconectar"}
                </button>
              ) : (
                <p className="texto-menor secundario">
                  Esta agenda está vinculada via variável de ambiente de desenvolvimento.
                </p>
              )
            ) : erroAgenda === undefined ? (
              <button
                className="botao"
                type="button"
                disabled={ocupado || oauthConfigurado === false}
                onClick={() => { void conectar(); }}
              >
                {acaoAgenda === "conectar" ? "Abrindo autorização…" : "Conectar Google Calendar"}
              </button>
            ) : null
          )}
        </section>
      )}

      {bloqueio && <EstadoBloqueio frase={bloqueio.mensagem} causa={causaDoBloqueio(bloqueio.categoria, "pedido")} />}

      {erro !== undefined && (
        <AvisoErro
          erro={erro}
          mensagem="Não foi possível salvar seu perfil agora. Seus horários continuam preenchidos."
        />
      )}

      <div className="acoes">
        {passo > 0 && (
          <button className="botao" type="button" disabled={ocupado} onClick={() => navegar(passo - 1)}>
            Voltar
          </button>
        )}

        {passo < 2 ? (
          <>
            <button className="botao botao--principal" type="submit" disabled={ocupado}>
              {salvandoPerfil ? "Salvando perfil…" : "Continuar"}
            </button>
            <button className="botao" type="button" disabled={ocupado} onClick={irParaHoje}>
              Pular por agora
            </button>
          </>
        ) : agenda?.conectada ? (
          <>
            <button
              className="botao botao--principal"
              type="submit"
              disabled={ocupado || consultandoAgenda || !cronotipo}
            >
              {enviando ? "Concluindo…" : "Concluir e ir para Hoje"}
            </button>
            {!cronotipo && (
              <button className="botao" type="button" disabled={ocupado} onClick={irParaHoje}>
                Ir para Hoje
              </button>
            )}
          </>
        ) : (
          <button className="botao botao--principal" type="button" disabled={ocupado} onClick={irParaHoje}>
            Agora não
          </button>
        )}
      </div>
    </form>
  );
}
