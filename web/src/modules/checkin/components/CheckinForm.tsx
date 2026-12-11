"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { ApiError, ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { BloqueioError } from "@/lib/veredito";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { EscolhaUnica } from "@/modules/fluxo/components/EscolhaUnica";
import { EstadoBloqueio, causaDoBloqueio } from "@/modules/fluxo/components/EstadoBloqueio";
import { enviarCheckin, obterUltimoCheckin } from "@/modules/fluxo/service";
import type { CheckInRegistrado, UltimoCheckIn } from "@/modules/fluxo/types";

import { RecalculoCheckin } from "./RecalculoCheckin";
import { CheckinVoz, type ExtracaoVoz } from "./CheckinVoz";
import "./checkin.css";

const notas = [1, 2, 3, 4, 5].map((nota) => ({ valor: nota, rotulo: String(nota) }));
const ajuda = "1 = muito baixo, 5 = muito alto";

function capacidade(valor: number) {
  return new Intl.NumberFormat("pt-BR", { style: "percent" }).format(valor);
}

function dataLocal(data: string) {
  return new Intl.DateTimeFormat("pt-BR", { timeZone: "UTC" }).format(new Date(`${data}T00:00:00Z`));
}

export function CheckinForm() {
  const { definir } = useFluxo();
  const [energia, setEnergia] = useState<number | null>(null);
  const [estresse, setEstresse] = useState<number | null>(null);
  const [humor, setHumor] = useState<number | null>(null);
  const [sono, setSono] = useState<number | null>(null);
  const [fadiga, setFadiga] = useState<number | null>(null);
  const [horas, setHoras] = useState("");
  const [ultimo, setUltimo] = useState<UltimoCheckIn>();
  const [historicoEstado, setHistoricoEstado] = useState<"carregando" | "vazio" | "pronto">("carregando");
  const [erroHistorico, setErroHistorico] = useState<unknown>();
  const [tentativa, setTentativa] = useState(0);
  const [registrado, setRegistrado] = useState<CheckInRegistrado>();
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<unknown>();
  const [bloqueio, setBloqueio] = useState<BloqueioError>();
  const [modo, setModo] = useState<"manual" | "voz" | "revisao">("manual");
  const [extracao, setExtracao] = useState<ExtracaoVoz>();
  const gravando = useRef(false);
  const tituloResultado = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const energiaInicial = Number(params.get("energia"));
    if (Number.isInteger(energiaInicial) && energiaInicial >= 1 && energiaInicial <= 5) {
      setEnergia((atual) => (atual === null ? energiaInicial : atual));
    }
  }, []);

  useEffect(() => {
    const controle = new AbortController();
    setHistoricoEstado("carregando");
    setErroHistorico(undefined);
    obterUltimoCheckin(controle.signal)
      .then((dados) => {
        if (controle.signal.aborted) return;
        setUltimo(dados);
        setHistoricoEstado("pronto");
      })
      .catch((falha: unknown) => {
        if (controle.signal.aborted || ehCancelamento(falha)) return;
        if (falha instanceof ApiError && falha.status === 404) {
          setUltimo(undefined);
          setHistoricoEstado("vazio");
        } else {
          setErroHistorico(falha);
          setHistoricoEstado(ultimo ? "pronto" : "vazio");
        }
      });
    return () => controle.abort();
  }, [tentativa]);

  useEffect(() => {
    if (registrado) tituloResultado.current?.focus();
  }, [registrado]);

  function mudarModo(destino: "manual" | "voz") {
    setModo(destino);
    if (destino === "voz") setExtracao(undefined);
    setErro(undefined);
    setBloqueio(undefined);
  }

  function revisar(dados: ExtracaoVoz) {
    setExtracao(dados);
    setEnergia(dados.energia);
    setEstresse(dados.estresse);
    setHoras(dados.horas_sono === null ? "" : String(dados.horas_sono));
    setModo("revisao");
  }

  function recarregarHistorico() {
    setTentativa((n) => n + 1);
  }

  async function enviar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    if (gravando.current || registrado) return;
    const horasSono = Number(horas);
    if (energia === null || estresse === null || !horas || !Number.isFinite(horasSono) || horasSono < 0 || horasSono > 24) {
      setErro("Informe sua energia, seu estresse e entre 0 e 24 horas de sono.");
      return;
    }

    gravando.current = true;
    setEnviando(true);
    setErro(undefined);
    setBloqueio(undefined);
    const escalas = { humor: humor ?? undefined, sono: sono ?? undefined, fadiga: fadiga ?? undefined };
    try {
      const resposta = await enviarCheckin({ energia, estresse, horas_sono: horasSono }, escalas);
      const checkin = { energia: resposta.energia, estresse: resposta.estresse, horas_sono: resposta.horas_sono };
      definir({
        checkin,
        escalas: humor !== null && sono !== null && fadiga !== null ? { humor, estresse, sono, fadiga } : null,
      });
      setExtracao(undefined);
      setRegistrado(resposta);
    } catch (falha) {
      if (falha instanceof BloqueioError) setBloqueio(falha);
      else setErro(falha);
    } finally {
      gravando.current = false;
      setEnviando(false);
    }
  }

  if (registrado) {
    return (
      <div className="checkin">
        <section className="checkin__cartao checkin__resultado">
          <h2 ref={tituloResultado} tabIndex={-1}>Check-in registrado</h2>
          {typeof registrado.indice_capacidade === "number" && (
            <p>
              Índice de capacidade <strong>{capacidade(registrado.indice_capacidade)}</strong>
            </p>
          )}
          <p className="secundario">O StudyBuddy usa este registro ao montar ou recalcular seu planejamento.</p>
        </section>

        <RecalculoCheckin dataReferencia={registrado.data_referencia} />

        <div className="acoes">
          <Link className="botao" href="/hoje">Ir para Hoje</Link>
          <Link className="botao" href="/materiais">Ir para Materiais</Link>
        </div>
      </div>
    );
  }

  const orientacaoReenvio = erro instanceof ApiError && erro.status >= 500;

  return (
    <div className="checkin">
      <section className="checkin__cartao" aria-labelledby="checkin-historico">
        <h2 id="checkin-historico">Último registro</h2>
        {historicoEstado === "carregando" && !ultimo && <p role="status">Consultando seu último check-in…</p>}
        {erroHistorico !== undefined && (
          <AvisoErro
            titulo={ultimo ? "Não foi possível atualizar o último check-in" : "Não foi possível consultar seu último check-in"}
            erro={erroHistorico}
            mensagem="Não foi possível consultar seu último check-in."
            tentarNovamente={recarregarHistorico}
            rotuloTentativa="Tentar consultar novamente"
            desabilitarTentativa={historicoEstado === "carregando"}
          />
        )}
        {historicoEstado === "vazio" && erroHistorico === undefined && !ultimo && (
          <p className="secundario">Você ainda não registrou um check-in.</p>
        )}
        {ultimo && (
          <>
            <p>
              <time dateTime={ultimo.data_referencia}>{dataLocal(ultimo.data_referencia)}</time>
            </p>
            <dl className="checkin__resumo">
              <div>
                <dt>Energia</dt>
                <dd>{ultimo.checkin.energia}/5</dd>
              </div>
              <div>
                <dt>Estresse</dt>
                <dd>{ultimo.checkin.estresse}/5</dd>
              </div>
              <div>
                <dt>Sono</dt>
                <dd>{ultimo.checkin.horas_sono.toLocaleString("pt-BR")} h</dd>
              </div>
              <div>
                <dt>Capacidade</dt>
                <dd>{capacidade(ultimo.indice_capacidade)}</dd>
              </div>
            </dl>
          </>
        )}
      </section>

      <div className="acoes" aria-label="Forma de preenchimento" role="group">
        <button
          className="botao"
          type="button"
          aria-pressed={modo === "manual"}
          disabled={enviando}
          onClick={() => mudarModo("manual")}
        >
          Preencher manualmente
        </button>
        <button
          className="botao"
          type="button"
          aria-pressed={modo !== "manual"}
          disabled={enviando}
          onClick={() => mudarModo("voz")}
        >
          {modo === "revisao" ? "Gravar novamente" : "Falar em vez de digitar"}
        </button>
      </div>

      {modo === "voz" ? (
        <CheckinVoz revisar={revisar} aoAlternarManual={() => mudarModo("manual")} />
      ) : (
        <form className="checkin__cartao" onSubmit={(e) => { void enviar(e); }} aria-busy={enviando}>
          <h2>{extracao ? "Revise os dados extraídos" : "Como você está agora?"}</h2>
          {extracao && (
            <div className="checkin__voz">
              <p>Confira a transcrição e os valores extraídos antes de salvar. Campos sem evidência ficaram em branco.</p>
              <blockquote className="checkin__transcricao">{extracao.transcricao}</blockquote>
              {extracao.campos_faltantes.length > 0 && (
                <p>
                  Complete{" "}
                  {extracao.campos_faltantes
                    .map((campo) => ({ energia: "energia", estresse: "estresse", horas_sono: "horas de sono" }[campo] ?? campo))
                    .join(", ")}
                  .
                </p>
              )}
              {extracao.avisos && extracao.avisos.length > 0 && (
                <ul>
                  {extracao.avisos.map((aviso, i) => (
                    <li key={i}>{aviso}</li>
                  ))}
                </ul>
              )}
            </div>
          )}

          <EscolhaUnica rotulo="Energia agora" valor={energia} opcoes={notas} aoMudar={setEnergia} ajuda={ajuda} />
          <EscolhaUnica rotulo="Estresse agora" valor={estresse} opcoes={notas} aoMudar={setEstresse} ajuda={ajuda} />

          <label className="campo__etiqueta">
            Horas de sono na última noite
            <input
              className="entrada entrada--horas"
              type="number"
              inputMode="decimal"
              min={0}
              max={24}
              step="any"
              required
              value={horas}
              onChange={(evento) => setHoras(evento.target.value)}
            />
          </label>

          <details className="checkin__detalhes">
            <summary>Detalhes opcionais</summary>
            <EscolhaUnica rotulo="Humor" valor={humor} opcoes={notas} aoMudar={setHumor} ajuda="1 = muito ruim, 5 = muito bom" />
            <EscolhaUnica rotulo="Qualidade do sono" valor={sono} opcoes={notas} aoMudar={setSono} ajuda="1 = muito ruim, 5 = muito boa" />
            <EscolhaUnica rotulo="Fadiga" valor={fadiga} opcoes={notas} aoMudar={setFadiga} ajuda={ajuda} />
          </details>

          {bloqueio && <EstadoBloqueio frase={bloqueio.mensagem} causa={causaDoBloqueio(bloqueio.categoria, "pedido")} />}

          {erro !== undefined && (
            <AvisoErro
              titulo={orientacaoReenvio ? "Confirmação pendente — confira o último check-in antes de reenviar" : undefined}
              erro={erro}
              mensagem="Não foi possível confirmar o registro. Seus dados continuam preenchidos."
              acoes={
                MODO === "real" ? (
                  <button className="botao" type="button" disabled={enviando} onClick={recarregarHistorico}>
                    Consultar último check-in
                  </button>
                ) : undefined
              }
            />
          )}

          <div className="acoes">
            <button type="submit" className="botao botao--principal" disabled={enviando}>
              {enviando ? "Registrando…" : extracao ? "Confirmar e registrar check-in" : "Registrar check-in"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
