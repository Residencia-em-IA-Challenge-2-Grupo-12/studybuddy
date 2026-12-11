"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { obterSessao } from "@/lib/sessao";
import { lerPreferenciasNotificacao } from "@/modules/conta/service";

type Notificacao = { id: string; tipo: "checkin_matinal"; data_referencia: string; mensagem: string };

const INTERVALO_MS = 5 * 60_000;

/** Check-in matinal agendado ([1.4]): a API cria o aviso na hora de acordar e a web consulta ao navegar, ao voltar
 *  para a aba e a cada cinco minutos. É só um lembrete: falha aqui não aparece para o estudante. */
export function AvisoCheckin() {
  const caminho = usePathname();
  const [aviso, setAviso] = useState<Notificacao>();

  useEffect(() => {
    if (MODO !== "real") return;
    const controle = new AbortController();
    async function consultar() {
      const sessao = obterSessao();
      if (!sessao) return;
      if (!lerPreferenciasNotificacao().lembreteCheckin) { // desligado em Conta > Notificações
        setAviso(undefined);
        return;
      }
      try {
        const lista = await api<Notificacao[]>(
          `/estudantes/${encodeURIComponent(sessao.estudante_id)}/notificacoes`, { signal: controle.signal });
        if (!controle.signal.aborted) setAviso(lista[0]);
      } catch {
        // Sem aviso desta vez; a próxima consulta tenta de novo.
      }
    }
    const aoVoltar = () => { if (document.visibilityState === "visible") void consultar(); };
    void consultar();
    document.addEventListener("visibilitychange", aoVoltar);
    const relogio = window.setInterval(aoVoltar, INTERVALO_MS);
    return () => {
      controle.abort();
      document.removeEventListener("visibilitychange", aoVoltar);
      window.clearInterval(relogio);
    };
  }, [caminho]);

  async function dispensar(id: string) {
    const sessao = obterSessao();
    setAviso(undefined);
    if (!sessao) return;
    try {
      await api(`/estudantes/${encodeURIComponent(sessao.estudante_id)}/notificacoes/${encodeURIComponent(id)}/lida`, { method: "POST" });
    } catch {
      // Não gravou: o aviso volta na próxima consulta.
    }
  }

  if (!aviso || caminho === "/check-in") return null;
  return (
    <aside className="pagina" style={{ paddingBottom: 0 }} aria-label="Check-in da manhã">
      <div className="nota-processamento" role="status">
        <p>{aviso.mensagem}</p>
        <div className="acoes">
          <Link className="botao botao--principal" href="/check-in">Fazer check-in</Link>
          <button type="button" className="botao" onClick={() => { void dispensar(aviso.id); }}>Agora não</button>
        </div>
      </div>
    </aside>
  );
}
