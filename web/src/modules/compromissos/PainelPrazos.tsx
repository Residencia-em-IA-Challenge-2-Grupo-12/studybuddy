"use client";

import { useEffect, useState } from "react";
import { ehCancelamento } from "@/lib/api";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { carregarPrazos, type Prazo } from "./service";

function dataLocal() {
  const agora = new Date();
  const dois = (n: number) => String(n).padStart(2, "0");
  return `${agora.getFullYear()}-${dois(agora.getMonth() + 1)}-${dois(agora.getDate())}`;
}

const formatarData = new Intl.DateTimeFormat("pt-BR", { day: "numeric", month: "short", timeZone: "UTC" });

function Lista({ titulo, prazos, id }: { titulo: string; prazos: Prazo[]; id: string }) {
  return (
    <section className="agenda-cartao" aria-labelledby={id}>
      <h2 id={id}>{titulo}</h2>
      {prazos.length === 0 ? <p className="secundario">Nenhum prazo neste período.</p> : (
        <ul className="agenda-lista">
          {prazos.map((prazo) => (
            <li className="agenda-item" key={`${prazo.origem}:${prazo.id}`}>
              <div>
                <strong>{prazo.titulo}</strong>
                <p className="secundario">{prazo.disciplina ?? (prazo.origem === "meta" ? "Meta de estudo" : "Material")}</p>
                <p className="texto-menor secundario">
                  {[
                    prazo.carga && `Carga ${prazo.carga}`,
                    prazo.dificuldade !== null && `${prazo.origem === "meta" ? "Prioridade" : "Dificuldade"} ${prazo.dificuldade}/5`,
                    prazo.horas_estimadas !== null && `${prazo.horas_estimadas.toLocaleString("pt-BR")} ${prazo.origem === "meta" ? "h/semana" : "h"}`,
                  ].filter(Boolean).join(" · ")}
                </p>
              </div>
              <div className="agenda-data" data-proximo={prazo.dias_restantes <= 1}>
                <time dateTime={prazo.prazo}>{formatarData.format(new Date(`${prazo.prazo}T00:00:00Z`))}</time>
                <span>{prazo.dias_restantes === 0 ? "Hoje" : prazo.dias_restantes === 1 ? "Amanhã" : `Em ${prazo.dias_restantes} dias`}</span>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function PainelPrazos() {
  const [dados, setDados] = useState<{ hoje: Prazo[]; proximos: Prazo[] }>();
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState<unknown>();
  const [tentativa, setTentativa] = useState(0);

  useEffect(() => {
    let controle: AbortController | undefined;
    let data = "";

    function atualizar() {
      controle?.abort();
      const atual = new AbortController();
      controle = atual;
      data = dataLocal();
      setCarregando(true);
      setErro(undefined);
      carregarPrazos(data, atual.signal)
        .then((resposta) => {
          if (!atual.signal.aborted) {
            setDados(resposta);
            setErro(undefined);
          }
        })
        .catch((falha: unknown) => {
          if (!atual.signal.aborted && !ehCancelamento(falha)) setErro(falha);
        })
        .finally(() => {
          if (!atual.signal.aborted) setCarregando(false);
        });
    }

    function aoVoltar() {
      if (document.visibilityState === "visible") atualizar();
    }

    atualizar();
    window.addEventListener("focus", aoVoltar);
    document.addEventListener("visibilitychange", aoVoltar);
    const relogio = window.setInterval(() => {
      if (data !== dataLocal()) atualizar();
    }, 30_000);
    return () => {
      controle?.abort();
      window.removeEventListener("focus", aoVoltar);
      document.removeEventListener("visibilitychange", aoVoltar);
      window.clearInterval(relogio);
    };
  }, [tentativa]);

  if (!dados && erro !== undefined) {
    return (
      <section className="agenda-cartao">
        <h2>Prazos</h2>
        <AvisoErro
          titulo="Não foi possível consultar os prazos"
          erro={erro}
          mensagem="Não foi possível consultar os prazos."
          tentarNovamente={() => setTentativa((n) => n + 1)}
          desabilitarTentativa={carregando}
        />
      </section>
    );
  }
  if (!dados) return <p role="status">Carregando prazos…</p>;

  return (
    <div className="agenda-prazos">
      {erro !== undefined && (
        <AvisoErro
          titulo="Não foi possível atualizar os prazos — exibindo dados carregados anteriormente"
          erro={erro}
          mensagem="Não foi possível atualizar os prazos."
          tentarNovamente={() => setTentativa((n) => n + 1)}
          desabilitarTentativa={carregando}
        />
      )}
      <Lista id="prazos-hoje" titulo="Hoje" prazos={dados.hoje} />
      <Lista id="prazos-proximos" titulo="Próximos 7 dias" prazos={dados.proximos} />
    </div>
  );
}
