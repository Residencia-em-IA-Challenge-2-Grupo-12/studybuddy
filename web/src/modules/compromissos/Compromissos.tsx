"use client";

import { useState, type FormEvent } from "react";

import type { CompromissosOut, JanelaHTTP } from "@/lib/contrato-jornada";
import { hoje, rotuloDia, segundaDaSemana, somarDias } from "@/modules/jornada/datas";
import { listarCompromissos, obterPerfilDaJornada, salvarCompromissos } from "@/modules/jornada/service";
import { mensagemErro, useLeitura } from "@/modules/jornada/useLeitura";

const horaCompleta = (hora: string) => hora.length === 5 ? `${hora}:00` : hora;

function Editor({ dados, fuso }: { dados: CompromissosOut; fuso?: string }) {
  const [salvos, setSalvos] = useState(dados);
  const [itens, setItens] = useState(dados.compromissos);
  const [semana, setSemana] = useState(() => segundaDaSemana(hoje(fuso)));
  const [edicao, setEdicao] = useState<number>();
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState("");
  const [aviso, setAviso] = useState("");
  const ate = somarDias(semana, 6);
  const itensDaSemana = itens.map((janela, indice) => ({ janela, indice }))
    .filter(({ janela }) => semana <= janela.dia && janela.dia <= ate)
    .sort((a, b) => a.janela.dia.localeCompare(b.janela.dia) || a.janela.inicio.localeCompare(b.janela.inicio));
  const janela = edicao === undefined ? null : itens[edicao];

  function incluir(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    const form = evento.currentTarget;
    const campos = new FormData(form);
    const dia = String(campos.get("dia"));
    const inicio = String(campos.get("inicio"));
    const fim = String(campos.get("fim"));
    if (horaCompleta(inicio) >= horaCompleta(fim)) {
      setErro("Escolha um horário de fim posterior ao início.");
      return;
    }
    const repeticoes = janela ? 1 : Number(campos.get("semanas"));
    const novos: JanelaHTTP[] = Array.from({ length: repeticoes }, (_, i) => ({ dia: somarDias(dia, i * 7), inicio, fim }));
    const outros = itens.filter((_, indice) => indice !== edicao);
    if (novos.some((novo) => outros.some((item) =>
      item.dia === novo.dia && horaCompleta(item.inicio) === horaCompleta(inicio) &&
      horaCompleta(item.fim) === horaCompleta(fim)))) {
      setErro("Já existe um compromisso com esse horário.");
      return;
    }
    if (outros.length + novos.length > 1000) {
      setErro("Você pode registrar até 1.000 horários.");
      return;
    }
    setItens([...outros, ...novos]);
    setSemana(segundaDaSemana(dia));
    setEdicao(undefined);
    setErro("");
    setAviso("Alteração na lista. Salve para atualizar seu planejamento.");
    form.reset();
  }

  async function salvar() {
    setOcupado(true);
    setErro("");
    setAviso("");
    try {
      const resultado = await salvarCompromissos({ compromissos: itens, sem_compromissos_fixos: itens.length === 0 });
      setItens(resultado.compromissos);
      setSalvos(resultado);
      setAviso(itens.length ? "Compromissos salvos." : "Ausência de compromissos fixos registrada.");
    } catch (erro) {
      setErro(mensagemErro(erro));
    } finally {
      setOcupado(false);
    }
  }

  return (
    <div className="pilha">
      <section className="cartao">
        <div className="titulo-acoes">
          <div>
            <h2>Compromissos fixos</h2>
            <p className="secundario">{rotuloDia(semana)} a {rotuloDia(ate)}</p>
          </div>
          <div className="acoes">
            <button className="botao" type="button" aria-label="Semana anterior" onClick={() => setSemana(somarDias(semana, -7))}>←</button>
            <button className="botao" type="button" onClick={() => setSemana(segundaDaSemana(hoje(fuso)))}>Esta semana</button>
            <button className="botao" type="button" aria-label="Próxima semana" onClick={() => setSemana(somarDias(semana, 7))}>→</button>
          </div>
        </div>
        {itensDaSemana.length ? (
          <ul className="lista-compromissos">
            {itensDaSemana.map(({ janela, indice }) => (
              <li key={`${janela.dia}-${janela.inicio}-${indice}`} className="titulo-acoes">
                <span><strong>{rotuloDia(janela.dia)}</strong> · {janela.inicio.slice(0, 5)}–{janela.fim.slice(0, 5)}</span>
                <div className="acoes">
                  <button type="button" className="botao" disabled={ocupado} onClick={() => {
                    setEdicao(indice);
                    setErro("");
                  }}>Editar</button>
                  <button type="button" className="botao" disabled={ocupado} onClick={() => {
                    setItens(itens.filter((_, i) => i !== indice));
                    setEdicao(undefined);
                    setAviso("Compromisso removido da lista. Salve para confirmar.");
                  }}>Remover</button>
                </div>
              </li>
            ))}
          </ul>
        ) : <p className="secundario">Nenhum compromisso nesta semana.</p>}
      </section>

      <section className="cartao">
        <h2>{janela ? "Editar horário" : "Adicionar horário"}</h2>
        <form key={edicao ?? semana} className="formulario" onSubmit={incluir}>
          <label className="campo__etiqueta">Data
            <input className="entrada" name="dia" type="date" defaultValue={janela?.dia ?? semana} required />
          </label>
          <div className="campo__linha">
            <label className="campo__etiqueta">Início
              <input className="entrada" name="inicio" type="time" defaultValue={janela?.inicio} required />
            </label>
            <label className="campo__etiqueta">Fim
              <input className="entrada" name="fim" type="time" defaultValue={janela?.fim} required />
            </label>
          </div>
          {!janela && (
            <label className="campo__etiqueta">Semanas consecutivas (incluindo a primeira)
              <input className="entrada" name="semanas" type="number" min={1} max={52} defaultValue={1} required />
            </label>
          )}
          <div className="acoes">
            <button className="botao botao--secundario" disabled={ocupado}>{janela ? "Atualizar na lista" : "Adicionar à lista"}</button>
            {janela && <button type="button" className="botao" onClick={() => setEdicao(undefined)}>Cancelar edição</button>}
          </div>
        </form>
      </section>
      {erro && <p className="falha" role="alert">{erro}</p>}
      {aviso && <p className="aviso" role="status">{aviso}</p>}
      <button className="botao botao--principal" type="button" onClick={() => void salvar()}
        disabled={ocupado || janela !== null || (itens === salvos.compromissos && (itens.length > 0 || salvos.sem_compromissos_fixos))}>
        {ocupado ? "Salvando…" : itens.length === 0 ? "Confirmar que não tenho compromissos fixos" : "Salvar compromissos"}
      </button>
    </div>
  );
}

export function Compromissos() {
  const compromissos = useLeitura(listarCompromissos);
  const perfil = useLeitura(obterPerfilDaJornada);
  const erro = compromissos.erro || perfil.erro;
  if (erro) return (
    <div>
      <p className="falha" role="alert">{erro}</p>
      <button type="button" className="botao" onClick={() => {
        compromissos.recarregar();
        perfil.recarregar();
      }}>Tentar novamente</button>
    </div>
  );
  return compromissos.dados && perfil.dados
    ? <Editor dados={compromissos.dados} fuso={perfil.dados.perfil?.fuso_horario} />
    : <p role="status">Carregando compromissos.</p>;
}
