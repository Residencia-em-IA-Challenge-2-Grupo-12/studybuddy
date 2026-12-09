"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { destinoInterno } from "@/lib/destino";
import { guardarSessao, obterSessao } from "@/lib/sessao";
import { obterTermo } from "@/modules/conta/service";
import { lerVoltaGoogle, limparVoltaGoogle } from "@/modules/conta/volta-google";
import { aceitarLGPD, trocarCodigoGoogle } from "@/modules/jornada/service";
import { mensagemErro, useLeitura } from "@/modules/jornada/useLeitura";

function Consentimento({ concluir }: { concluir: () => void }) {
  const { dados: termo, erro, recarregar } = useLeitura(obterTermo);
  const [salvando, setSalvando] = useState(false);
  const [falha, setFalha] = useState("");

  async function aceitar(evento: FormEvent) {
    evento.preventDefault();
    const sessao = obterSessao();
    if (!termo || !sessao || salvando) return;
    setSalvando(true);
    setFalha("");
    try {
      await aceitarLGPD({ aceito: true, versao_termo: termo.versao });
      if (obterSessao()?.token !== sessao.token) return;
      guardarSessao({ ...sessao, consentimento_lgpd_pendente: false });
      concluir();
    } catch (erro) {
      setFalha(mensagemErro(erro));
    } finally {
      setSalvando(false);
    }
  }

  return (
    <form className="formulario" onSubmit={aceitar}>
      {termo ? (
        <>
          <p className="texto-menor termo-lgpd">{termo.texto}</p>
          <label><input type="checkbox" required /> Li e aceito o termo (versão {termo.versao}).</label>
          <button className="botao botao--principal" disabled={salvando}>Aceitar e continuar</button>
        </>
      ) : erro ? (
        <>
          <p role="alert" className="falha">{erro}</p>
          <button type="button" className="botao" onClick={recarregar}>Recarregar termo</button>
        </>
      ) : <p role="status">Carregando o termo.</p>}
      {falha && <p role="alert" className="falha">{falha}</p>}
      <Link href="/entrar">Voltar para a entrada</Link>
    </form>
  );
}

export default function RetornoGoogle() {
  const router = useRouter();
  const [pendente, setPendente] = useState(false);
  const [erro, setErro] = useState("");
  const iniciado = useRef(false);
  const volta = useRef("/onboarding");

  function concluir() {
    limparVoltaGoogle();
    router.replace(volta.current);
  }

  useEffect(() => {
    if (iniciado.current) return;
    iniciado.current = true;
    const url = new URL(window.location.href);
    volta.current = destinoInterno(url.searchParams.get("volta") ?? lerVoltaGoogle());
    const codigo = new URLSearchParams(url.hash.slice(1)).get("codigo");
    if (url.hash) window.history.replaceState(window.history.state, "", url.pathname + url.search);

    async function recuperar() {
      const sessao = codigo ? await trocarCodigoGoogle(codigo) : obterSessao();
      if (!sessao) {
        setErro("O código de entrada está ausente ou já foi usado. Inicie a entrada novamente.");
        return;
      }
      if (codigo) guardarSessao(sessao);
      if (sessao.consentimento_lgpd_pendente) setPendente(true);
      else concluir();
    }

    void recuperar().catch((falha: unknown) => setErro(mensagemErro(falha)));
  }, []);

  return (
    <main id="conteudo" tabIndex={-1} className="pagina">
      <h1>{pendente ? "Consentimento LGPD" : "Concluir entrada"}</h1>
      {pendente ? <Consentimento concluir={concluir} /> : erro ? (
        <>
          <p className="falha" role="alert">{erro}</p>
          <Link href={`/entrar?volta=${encodeURIComponent(volta.current)}`}>Voltar para a entrada</Link>
        </>
      ) : <p role="status">Verificando a sessão.</p>}
    </main>
  );
}
