"use client";

import { useId, useState, type FormEvent } from "react";

import type { BlocoPlano, CheckinDiarioIn, CheckinDiarioOut, CheckinSessaoIn, CheckinsOut, PlanoConfirmadoOut } from "@/lib/contrato-jornada";
import { EscolhaUnica } from "@/modules/fluxo/components/EscolhaUnica";
import { Dialogo } from "@/modules/jornada/Dialogo";
import { rotuloDia } from "@/modules/jornada/datas";
import { enviarCheckin, registrarSessao } from "@/modules/jornada/service";
import { mensagemErro } from "@/modules/jornada/useLeitura";

type Painel = "Rápido" | "Detalhado" | "Sessão" | "Meus padrões";
const PAINEIS: Painel[] = ["Rápido", "Detalhado", "Sessão", "Meus padrões"];
const NOTAS = [1, 2, 3, 4, 5].map((nota) => ({ valor: nota, rotulo: String(nota) }));
const STATUS: { valor: CheckinSessaoIn["status"]; rotulo: string }[] = [
  { valor: "concluido", rotulo: "Concluída" },
  { valor: "parcial", rotulo: "Parcial" },
  { valor: "pulado", rotulo: "Não feita" },
];

function media(valores: (number | null)[]) {
  const medidos = valores.filter((valor): valor is number => valor !== null);
  return medidos.length ? (medidos.reduce((a, b) => a + b, 0) / medidos.length).toLocaleString("pt-BR", {
    maximumFractionDigits: 1,
  }) : "Sem registros";
}

function Padroes({ checkins, plano, semana, fim }: {
  checkins?: CheckinsOut; plano?: PlanoConfirmadoOut | null; semana: string; fim: string;
}) {
  if (!checkins || plano === undefined) return <p className="secundario">Os dados da semana ainda não estão disponíveis.</p>;
  const diarios = checkins.diarios.filter((dia) => !dia.pulado);
  const planejados = plano?.proposta.blocos ?? [];
  const ids = new Set(planejados.map((bloco) => bloco.bloco_ocorrencia_id));
  const sessoes = checkins.sessoes.filter((sessao) => ids.has(sessao.bloco_ocorrencia_id));
  const minutos = sessoes.flatMap((sessao) => sessao.minutos_reais === null ? [] : [sessao.minutos_reais]);
  const concluido = sessoes.filter((sessao) => sessao.status === "concluido").length;
  return (
    <section className="pilha" aria-label="Padrões da semana">
      <p className="secundario">{rotuloDia(semana)} a {rotuloDia(fim)} · {diarios.length} dias com registro</p>
      <dl className="metricas">
        <div><dt>Energia média</dt><dd>{media(diarios.map((dia) => dia.energia))}</dd></div>
        <div><dt>Estresse médio</dt><dd>{media(diarios.map((dia) => dia.estresse))}</dd></div>
        <div><dt>Sono médio (h)</dt><dd>{media(diarios.map((dia) => dia.horas_sono))}</dd></div>
        <div><dt>Sessões concluídas / previstas</dt><dd>{concluido} / {planejados.length}</dd></div>
        <div><dt>Minutos estudados</dt><dd>{minutos.length ? minutos.reduce((a, b) => a + b, 0) : "Sem registros"}</dd></div>
      </dl>
      <p className="texto-menor secundario">As médias incluem os valores padrão dos check-ins. Os dados são calculados neste navegador.</p>
    </section>
  );
}

export function CheckinDeck({ data, semana, fim, checkins, plano, blocos, fechar, atualizado, inicial = "Rápido" }: {
  data: string; semana: string; fim: string; checkins?: CheckinsOut; plano?: PlanoConfirmadoOut | null; blocos: BlocoPlano[];
  fechar: () => void; atualizado: (registro?: CheckinDiarioOut) => void; inicial?: Painel;
}) {
  const diario = checkins?.diarios.find((item) => item.data === data);
  const [painel, setPainel] = useState<Painel>(inicial);
  const idAbas = useId();
  const [energia, setEnergia] = useState<number | null>(diario?.energia ?? null);
  const [estresse, setEstresse] = useState<number | null>(diario?.estresse ?? null);
  const [horas, setHoras] = useState(diario?.horas_sono != null ? String(diario.horas_sono) : "");
  const [idBloco, setIdBloco] = useState(() => (blocos.find((bloco) => bloco.dia === data) ?? blocos[0])?.bloco_ocorrencia_id ?? "");
  const [ocupado, setOcupado] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [erro, setErro] = useState("");
  const sessao = checkins?.sessoes.find((item) => item.bloco_ocorrencia_id === idBloco);

  async function executar(acao: () => Promise<string>) {
    if (ocupado) return;
    setOcupado(true);
    setErro("");
    setFeedback("");
    try {
      setFeedback(await acao());
    } catch (erro) {
      setErro(mensagemErro(erro));
    } finally {
      setOcupado(false);
    }
  }

  function registrarDia(dados: CheckinDiarioIn) {
    void executar(async () => {
      // A API exige as quatro escalas legadas em registros ativos.
      const escalas = dados.pulado ? {} : {
        humor: diario?.humor ?? 3,
        qualidade_sono: diario?.qualidade_sono ?? 3,
        fadiga: 6 - (dados.energia ?? 3),
        estresse: dados.estresse ?? 3,
        nota_opcional: diario?.nota_opcional,
      };
      const registro = await enviarCheckin({ ...dados, ...escalas }, data);
      setEnergia(registro.energia);
      setEstresse(registro.estresse);
      setHoras(registro.horas_sono === null ? "" : String(registro.horas_sono));
      atualizado(registro);
      return dados.pulado ? "Check-in de hoje pulado." : "Check-in de hoje registrado.";
    });
  }

  function salvarSessao(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    const campos = new FormData(evento.currentTarget);
    const minutos = String(campos.get("minutos"));
    const status = STATUS.find(({ valor }) => valor === campos.get("status"))?.valor;
    if (!idBloco || !status) return;
    const minutosReais = Number(minutos);
    if (minutos !== "" && (!Number.isSafeInteger(minutosReais) || minutosReais < 0)) {
      setErro("Informe um número inteiro de minutos, a partir de zero.");
      return;
    }
    void executar(async () => {
      await registrarSessao(idBloco, { status, minutos_reais: minutos === "" ? null : minutosReais });
      atualizado();
      return "Registro da sessão salvo.";
    });
  }

  return (
    <Dialogo titulo="Check-in" fechar={fechar}>
      <div className="seletor" role="tablist" aria-label="Nível do check-in e padrões">
        {PAINEIS.map((item, indice) => (
          <button key={item} type="button" role="tab" id={`${idAbas}-${indice}`}
            aria-controls={`${idAbas}-painel`} aria-selected={painel === item} tabIndex={painel === item ? 0 : -1}
            disabled={ocupado} onClick={() => { setPainel(item); setErro(""); }}
            onKeyDown={(evento) => {
              const atalhos: Record<string, number> = {
                ArrowRight: (indice + 1) % PAINEIS.length,
                ArrowLeft: (indice + PAINEIS.length - 1) % PAINEIS.length,
                Home: 0,
                End: PAINEIS.length - 1,
              };
              const novo = atalhos[evento.key];
              if (novo === undefined) return;
              evento.preventDefault();
              setPainel(PAINEIS[novo]);
              setErro("");
              document.getElementById(`${idAbas}-${novo}`)?.focus();
            }}>{item}</button>
        ))}
      </div>
      <div className="pilha" role="tabpanel" id={`${idAbas}-painel`}
        aria-labelledby={`${idAbas}-${PAINEIS.indexOf(painel)}`} tabIndex={0}>
        {painel === "Rápido" && (
          <section className="formulario">
            <h3>Como está sua energia agora?</h3>
            <p className="texto-menor secundario">O registro rápido usa 3 para humor, estresse e qualidade do sono quando ainda não informados.</p>
            <div className="acoes" role="group" aria-label="Energia de 1 a 5">
              {NOTAS.map(({ valor, rotulo }) => (
                <button key={valor} type="button" className="botao" aria-label={`Registrar energia ${rotulo} de 5`} disabled={ocupado}
                  onClick={() => registrarDia({ energia: valor, estresse: diario?.estresse ?? null, horas_sono: diario?.horas_sono ?? null })}>{rotulo}</button>
              ))}
            </div>
            <button type="button" className="botao botao--secundario" disabled={ocupado}
              onClick={() => registrarDia({ energia: null, estresse: null, horas_sono: null, pulado: true })}>Pular hoje</button>
          </section>
        )}
        {painel === "Detalhado" && (
          <form className="formulario" onSubmit={(e) => {
            e.preventDefault();
            registrarDia({ energia, estresse, horas_sono: Number(horas) });
          }}>
            <p className="texto-menor secundario">Humor e qualidade do sono começam em 3 se ainda não informados. A fadiga é calculada a partir da energia.</p>
            <EscolhaUnica rotulo="Energia" valor={energia} opcoes={NOTAS} aoMudar={setEnergia} ajuda="1 = muito baixa, 5 = muito alta" />
            <EscolhaUnica rotulo="Estresse" valor={estresse} opcoes={NOTAS} aoMudar={setEstresse} ajuda="1 = muito baixo, 5 = muito alto" />
            <label className="campo__etiqueta">Horas de sono
              <input className="entrada" type="number" min={0} max={24} step="any" required value={horas}
                onChange={(e) => setHoras(e.target.value)} />
            </label>
            <button className="botao botao--principal" disabled={ocupado || energia === null || estresse === null || horas === ""}>Salvar check-in</button>
          </form>
        )}
        {painel === "Sessão" && (
          blocos.length ? (
            <div className="formulario">
              <label className="campo__etiqueta">Sessão planejada
                <select className="entrada" value={idBloco} onChange={(e) => setIdBloco(e.target.value)} disabled={ocupado}>
                  {blocos.map((bloco) => <option key={bloco.bloco_ocorrencia_id} value={bloco.bloco_ocorrencia_id}>
                    {rotuloDia(bloco.dia)} · {bloco.inicio.slice(0, 5)} · {bloco.disciplina}
                  </option>)}
                </select>
              </label>
              <form className="formulario" key={idBloco} onSubmit={salvarSessao}>
                <label className="campo__etiqueta">Resultado da sessão
                  <select className="entrada" name="status" defaultValue={sessao?.status ?? "concluido"} disabled={ocupado}>
                    {STATUS.map(({ valor, rotulo }) => <option key={valor} value={valor}>{rotulo}</option>)}
                  </select>
                </label>
                <label className="campo__etiqueta">Minutos estudados
                  <input className="entrada" type="number" name="minutos" min={0} step={1}
                    defaultValue={sessao?.minutos_reais ?? ""} disabled={ocupado} />
                </label>
                <button className="botao botao--principal" disabled={ocupado}>Salvar sessão</button>
              </form>
            </div>
          ) : <p className="secundario">Você ainda não tem sessões confirmadas para esta semana.</p>
        )}
        {painel === "Meus padrões" && <Padroes checkins={checkins} plano={plano} semana={semana} fim={fim} />}
      </div>
      {ocupado && <p role="status">Salvando registro.</p>}
      {erro && <p role="alert" className="falha">{erro}</p>}
      {feedback && <p role="status" className="aviso aviso--sucesso">{feedback}</p>}
    </Dialogo>
  );
}
