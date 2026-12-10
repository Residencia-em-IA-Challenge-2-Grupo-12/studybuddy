"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { ApiError, ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { obterSessao } from "@/lib/sessao";
import { BloqueioError } from "@/lib/veredito";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { EstadoBloqueio, causaDoBloqueio } from "@/modules/fluxo/components/EstadoBloqueio";
import { carregarContexto } from "@/modules/fluxo/service";
import type { Cronotipo } from "@/modules/fluxo/types";

import { consultarAgenda, consultarPerfil, desconectarAgenda, obterAutorizacao, type Agenda, type PerfilSalvo } from "../service";
import "./onboarding.css";

const cronotipos: { valor: Cronotipo; rotulo: string; descricao: string }[] = [
  { valor: "matutino", rotulo: "Matutino", descricao: "Tenho mais energia de manhã." },
  { valor: "vespertino", rotulo: "Vespertino", descricao: "Rendo melhor à tarde." },
  { valor: "noturno", rotulo: "Noturno", descricao: "Tenho mais foco à noite." },
];

const passos = ["Cronotipo", "Sono e rotina", "Google Calendar"];
const titulos = ["Quando você rende mais?", "Quando você dorme e come?", "Conecte seu Google Calendar"];
const padrao = {
  dormir: "22:00", acordar: "06:00", cafe: "07:00", almoco: "12:00", jantar: "19:00",
  inicio: "07:00", fim: "18:00", duracao: "60", incluirCafe: false,
};
type Horarios = typeof padrao;
type Rascunho = { cronotipo: Cronotipo; horarios: Horarios };

function horariosSalvos(perfil: PerfilSalvo): Horarios {
  return {
    dormir: perfil.sono.inicio, acordar: perfil.sono.fim,
    cafe: perfil.refeicoes.cafe ?? "", almoco: perfil.refeicoes.almoco, jantar: perfil.refeicoes.jantar,
    inicio: perfil.expediente_inicio, fim: perfil.expediente_fim,
    duracao: String(perfil.refeicoes.duracao_min), incluirCafe: perfil.refeicoes.incluir_cafe,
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
    return cronotipos.some(({ valor }) => valor === dados.cronotipo)
      && Object.entries(padrao).every(([campo, valor]) => typeof dados.horarios?.[campo as keyof Horarios] === typeof valor)
      ? dados : null;
  } catch {
    return null;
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

const mensagensRetorno: Record<string, string> = {
  negada: "A permissão foi negada. Você pode tentar novamente ou continuar sem o Google Calendar.",
  falha: "Não foi possível confirmar a autorização. Inicie a conexão novamente.",
  indisponivel: "O Google Calendar está indisponível agora. Você pode continuar com o onboarding.",
};

export function OnboardingForm() {
  const router = useRouter();
  const { definir } = useFluxo();
  const titulo = useRef<HTMLHeadingElement>(null);
  const [passo, setPasso] = useState(0);
  const [cronotipo, setCronotipo] = useState<Cronotipo>();
  const [horarios, setHorarios] = useState<Horarios>(padrao);
  const [carregando, setCarregando] = useState(MODO === "real");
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
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<unknown>();
  const [bloqueio, setBloqueio] = useState<BloqueioError>();

  useEffect(() => {
    if (MODO !== "real") return;
    const controle = new AbortController();
    const url = new URL(window.location.href);
    const retorno = url.searchParams.get("agenda");
    const rascunho = retorno ? recuperarRascunho() : null;
    void (async () => {
      try {
        const perfil = await consultarPerfil(controle.signal).catch((falha: unknown) => {
          if (falha instanceof ApiError && falha.status === 404) return undefined;
          throw falha;
        });
        if (controle.signal.aborted) return;
        if (perfil) setAgendaNoPerfil(perfil.agenda_conectada);
        if (rascunho) {
          setCronotipo(rascunho.cronotipo);
          setHorarios(rascunho.horarios);
          setPasso(2);
        } else if (perfil && !preenchimentoManual) {
          setCronotipo(perfil.cronotipo);
          setHorarios(horariosSalvos(perfil));
        }
        if (retorno && Object.hasOwn(mensagensRetorno, retorno)) setAvisoAgenda(mensagensRetorno[retorno]);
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
    if (passo !== 2 || MODO !== "real") return;
    const controle = new AbortController();
    setConsultandoAgenda(true);
    setErroAgenda(undefined);
    Promise.all([consultarAgenda(controle.signal), obterAutorizacao(controle.signal)])
      .then(([estado, autorizacao]) => {
        if (controle.signal.aborted) return;
        setAgenda(estado);
        setOauthConfigurado(autorizacao.configurado && Boolean(autorizacao.url));
        if (new URLSearchParams(window.location.search).get("agenda") === "conectada" && !estado.conectada) {
          setAvisoAgenda("A autorização terminou, mas a API ainda informa que a agenda está desconectada.");
        }
      })
      .catch((falha: unknown) => {
        if (!controle.signal.aborted && !ehCancelamento(falha)) setErroAgenda(falha);
      })
      .finally(() => {
        if (!controle.signal.aborted) setConsultandoAgenda(false);
      });
    return () => controle.abort();
  }, [passo, tentativaAgenda]);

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

  async function conectar() {
    if (!cronotipo || acaoAgenda) return;
    setAcaoAgenda("conectar");
    setErroAgenda(undefined);
    setAvisoAgenda("");
    try {
      const autorizacao = await obterAutorizacao();
      if (!autorizacao.configurado || !autorizacao.url) {
        setOauthConfigurado(false);
        return;
      }
      const destino = new URL(autorizacao.url);
      if (destino.origin !== "https://accounts.google.com") throw new Error("Origem de autorização inválida");
      const chave = chaveRascunho();
      if (!chave) throw new Error("Sessão indisponível");
      sessionStorage.setItem(chave, JSON.stringify({ cronotipo, horarios }));
      window.location.assign(destino.href);
    } catch (falha) {
      setErroAgenda(falha instanceof ApiError ? falha : "Não foi possível iniciar a autorização do Google Calendar. Tente novamente ou continue sem ele.");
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
      setAgenda({ conectada: false, modo: "somente_leitura", origem: "nenhuma" });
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
      return navegar(2);
    }
    if (enviando || acaoAgenda || consultandoAgenda) return;
    setEnviando(true);
    setErro(undefined);
    setBloqueio(undefined);
    try {
      const contexto = await carregarContexto({
        cronotipo,
        sono: { inicio: horarios.dormir, fim: horarios.acordar },
        refeicoes: {
          cafe: horarios.cafe || null, almoco: horarios.almoco, jantar: horarios.jantar,
          duracao_min: Number(horarios.duracao), incluir_cafe: horarios.incluirCafe,
        },
        expediente_inicio: horarios.inicio,
        expediente_fim: horarios.fim,
        agendaConectada: agenda?.conectada ?? agendaNoPerfil,
      });
      definir({ contexto, checkin: null, escalas: null, materiais: null });
      const chave = chaveRascunho();
      try { if (chave) sessionStorage.removeItem(chave); } catch { /* Armazenamento opcional. */ }
      router.push("/check-in");
    } catch (falha) {
      if (falha instanceof BloqueioError) setBloqueio(falha);
      else setErro(falha);
      setEnviando(false);
    }
  }

  if (carregando) return <p role="status">Carregando seu perfil…</p>;
  if (erroPerfil !== undefined && !preenchimentoManual) return (
    <div className="onboarding__cartao">
      <AvisoErro
        titulo="Não foi possível carregar seu perfil salvo"
        erro={erroPerfil}
        mensagem="Não foi possível carregar o perfil. Tente novamente."
        tentarNovamente={() => { setCarregando(true); setTentativa(tentativa + 1); }}
        acoes={
          <button className="botao" type="button" onClick={() => setPreenchimentoManual(true)}>
            Preencher horários manualmente
          </button>
        }
      />
    </div>
  );

  function campoHora(campo: Exclude<keyof Horarios, "incluirCafe" | "duracao">, rotulo: string, obrigatorio = true) {
    return (
      <label className="campo__etiqueta">
        {rotulo}
        <input className="entrada" type="time" step={1} required={obrigatorio} value={horarios[campo]}
          onChange={(evento) => atualizar(campo, evento.target.value)} />
      </label>
    );
  }

  return (
    <form className="onboarding" onSubmit={avancar}>
      {erroPerfil !== undefined && preenchimentoManual && (
        <AvisoErro
          titulo="Perfil anterior indisponível para consulta"
          erro={erroPerfil}
          mensagem="Você pode preencher os horários abaixo; para salvar no final, a conexão com a API precisará estar ativa."
          tentarNovamente={() => { setCarregando(true); setTentativa(tentativa + 1); }}
          rotuloTentativa="Tentar carregar perfil salvo"
        />
      )}
      <div>
        <p className="onboarding__etapa">Passo {passo + 1} de 3 · {passos[passo]}</p>
        <progress className="onboarding__progresso" aria-label="Progresso do onboarding" max={3} value={passo + 1} />
      </div>
      <h2 ref={titulo} tabIndex={-1}>{titulos[passo]}</h2>
      {passo === 0 && (
        <fieldset className="onboarding__opcoes">
          <legend className="sr-only">Cronotipo</legend>
          {cronotipos.map(({ valor, rotulo, descricao }) => (
            <label className="onboarding__cartao onboarding__opcao" key={valor}>
              <input name="cronotipo" type="radio" checked={cronotipo === valor} onChange={() => setCronotipo(valor)} required />
              <span><strong>{rotulo}</strong><span className="secundario">{descricao}</span></span>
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
              <input className="entrada" type="number" min={15} max={180} required value={horarios.duracao}
                onChange={(evento) => atualizar("duracao", evento.target.value)} />
            </label>
            <label className="onboarding__cafe">
              <input type="checkbox" checked={horarios.incluirCafe}
                onChange={(evento) => atualizar("incluirCafe", evento.target.checked)} />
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
        <section className="onboarding__cartao" aria-label="Estado do Google Calendar">
          <strong>Acesso somente leitura</strong>
          <p className="secundario">A conexão é opcional. O StudyBuddy usa seus eventos como horários ocupados.</p>
          {MODO === "mock" ? <p>O Google Calendar não opera em modo mock (disponível apenas em modo real com OAuth configurado).</p>
            : consultandoAgenda ? <p role="status">Consultando disponibilidade do Google Calendar…</p>
            : agenda?.conectada ? <p role="status">Google Calendar conectado.</p>
            : agenda && oauthConfigurado !== false ? <p role="status">Nenhuma agenda conectada.</p>
            : null}
          {avisoAgenda && <p role="status">{avisoAgenda}</p>}
          {MODO === "real" && !consultandoAgenda && oauthConfigurado === false && !agenda?.conectada && (
            <div className="aviso-servico" role="status">
              <strong>Integração indisponível neste ambiente</strong>
              <p className="texto-menor">
                As credenciais OAuth do Google Calendar não estão configuradas no servidor. Você pode concluir o onboarding normalmente sem conectar a agenda.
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
              desabilitarTentativa={consultandoAgenda || !!acaoAgenda}
            />
          )}
          {MODO === "real" && !consultandoAgenda && (agenda?.conectada
            ? agenda.origem === "banco" && (
              <button className="botao" type="button" disabled={!!acaoAgenda || enviando} onClick={desconectar}>
                {acaoAgenda === "desconectar" ? "Desconectando…" : "Desconectar Google Calendar"}
              </button>
            )
            : erroAgenda === undefined && oauthConfigurado === true && (
              <button className="botao" type="button" disabled={!!acaoAgenda || enviando} onClick={conectar}>
                {acaoAgenda === "conectar" ? "Abrindo autorização…" : "Conectar Google Calendar"}
              </button>
            ))}
        </section>
      )}
      {bloqueio && <EstadoBloqueio frase={bloqueio.mensagem} causa={causaDoBloqueio(bloqueio.categoria, "pedido")} />}
      {erro !== undefined && (
        <AvisoErro
          erro={erro}
          mensagem="Não foi possível concluir o onboarding agora. Seus horários continuam preenchidos."
        />
      )}
      <div className="acoes">
        {passo > 0 && <button className="botao" type="button" disabled={enviando || !!acaoAgenda} onClick={() => navegar(passo - 1)}>Voltar</button>}
        <button className="botao botao--principal" type="submit" disabled={enviando || !!acaoAgenda || (passo === 2 && consultandoAgenda)}>
          {enviando ? "Salvando perfil…" : passo < 2 ? "Continuar" : "Concluir e ir para o check-in"}
        </button>
      </div>
    </form>
  );
}
