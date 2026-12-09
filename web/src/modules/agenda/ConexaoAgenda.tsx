"use client";

import { useState } from "react";

import type { PerfilProntidaoOut, ReivindicacaoEscrita } from "@/lib/contrato-jornada";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { conectarCalendarPit, desconectarAgenda, obterPerfilDaJornada } from "@/modules/jornada/service";
import { mensagemErro, useLeitura } from "@/modules/jornada/useLeitura";

const CONEXOES = { nenhum: "Nenhuma agenda conectada", calendarpit: "CalendarPit conectado", google_calendar: "Google Calendar conectado" };

export function ConexaoAgenda({ bloqueado = false }: { bloqueado?: boolean }) {
  const { sincronizarAgenda, definirSincronizarAgenda } = useFluxo();
  const { dados, erro, recarregar } = useLeitura(obterPerfilDaJornada);
  const [provedorLocal, setProvedorLocal] = useState<PerfilProntidaoOut["provedor_agenda"]>();
  const [ocupado, setOcupado] = useState(false);
  const [falha, setFalha] = useState("");
  const provedor = provedorLocal ?? dados?.provedor_agenda;

  async function alterarConexao() {
    if (!provedor || ocupado) return;
    setOcupado(true);
    setFalha("");
    try {
      if (provedor === "nenhum") {
        const conexao = await conectarCalendarPit();
        setProvedorLocal(conexao.provedor_agenda);
      } else {
        await desconectarAgenda();
        definirSincronizarAgenda(false);
        setProvedorLocal("nenhum");
      }
    } catch (erro) {
      setFalha(mensagemErro(erro));
    } finally {
      setOcupado(false);
    }
  }

  return (
    <section className="cartao sem-impressao" aria-label="Integração com o calendário">
      <h2>Calendário externo</h2>
      <p className="secundario" role="status">{provedor ? CONEXOES[provedor] : erro ? "" : "Consultando conexão."}</p>
      {erro && (
        <>
          <p className="falha" role="alert">{erro}</p>
          <button type="button" className="botao" onClick={recarregar}>Consultar conexão novamente</button>
        </>
      )}
      {provedor && (
        <div className="formulario">
          <button type="button" className="botao botao--secundario" onClick={alterarConexao} disabled={ocupado || bloqueado}>
            {ocupado ? "Atualizando conexão…" : provedor === "nenhum" ? "Conectar CalendarPit" : "Desconectar agenda"}
          </button>
          <label className="controle-check">
            <input type="checkbox" role="switch" checked={sincronizarAgenda && provedor !== "nenhum"}
              disabled={provedor === "nenhum" || ocupado || bloqueado}
              onChange={(e) => definirSincronizarAgenda(e.target.checked)} />
            Sincronizar agenda ao confirmar o próximo plano
          </label>
          <p className="texto-menor secundario">Ao ativar, você autoriza o envio das sessões do próximo plano à agenda conectada.</p>
        </div>
      )}
      {falha && <p className="falha" role="alert">{falha}</p>}
    </section>
  );
}

const SINCRONIZACAO = {
  nao_solicitada: "Sincronização com a agenda externa não solicitada.",
  sincronizado: "Sessões sincronizadas com a agenda externa.",
  conflito_versao: "A agenda externa mudou. A sincronização ficou pendente.",
  falha_parcial: "Apenas parte das sessões foi sincronizada com a agenda externa.",
  erro: "A sincronização com a agenda externa falhou.",
};

export function FeedbackPlano({ claim }: { claim: ReivindicacaoEscrita }) {
  return (
    <div className="feedback-plano sem-impressao">
      <p className="aviso aviso--sucesso" role="status">Plano salvo no StudyBuddy</p>
      <p className={claim.status === "sincronizado" || claim.status === "nao_solicitada" ? "aviso" : "aviso aviso--atencao"}
        role="status">{SINCRONIZACAO[claim.status]}</p>
    </div>
  );
}
