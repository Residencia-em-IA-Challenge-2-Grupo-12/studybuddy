"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { obterSessao } from "@/lib/sessao";
import { useSessao } from "@/modules/conta/SessaoProvider";
import { aceitarConsentimento, minhaConta, obterTermo, trocarCodigoGoogle } from "@/modules/conta/service";
import type { Termo } from "@/modules/conta/types";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";

import "@/modules/conta/components/conta.css";

export default function RetornoGooglePage() {
  const iniciado = useRef(false);
  const destino = useRef("/onboarding");
  const { atualizarConta } = useSessao();
  const [termo, setTermo] = useState<Termo>();
  const [aceite, setAceite] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<unknown>();

  useEffect(() => {
    if (iniciado.current) return;
    iniciado.current = true;
    const codigo = new URLSearchParams(window.location.hash.slice(1)).get("codigo");
    window.history.replaceState(window.history.state, "", window.location.pathname);
    const voltarAoGerenciamento = window.sessionStorage.getItem("studybuddy.google.gerenciar") === "1";
    window.sessionStorage.removeItem("studybuddy.google.gerenciar");

    async function carregar() {
      try {
        if (codigo) await trocarCodigoGoogle(codigo);
        else if (!obterSessao()) {
          window.location.replace("/entrar?erro_google=falha");
          return;
        }
        const conta = await minhaConta();
        atualizarConta(conta);
        destino.current = voltarAoGerenciamento ? "/conta/gerenciar" : conta.lgpd_pendente ? "/onboarding" : "/hoje";
        if (conta.lgpd_pendente && !voltarAoGerenciamento) setTermo(await obterTermo());
        else window.location.replace(destino.current);
      } catch (falha) {
        setErro(falha);
      }
    }

    void carregar();
  }, [atualizarConta]);

  async function aceitar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    if (!termo || !aceite || enviando) return;
    setEnviando(true);
    setErro(undefined);
    try {
      atualizarConta(await aceitarConsentimento(termo.versao));
      window.location.replace(destino.current);
    } catch (falha) {
      setErro(falha);
      setEnviando(false);
    }
  }

  return (
    <main className="pagina">
      {termo ? (
        <form className="conta-cartao" onSubmit={aceitar}>
          <h1>Termo de uso e consentimento LGPD</h1>
          <p className="conta-termo__texto">{termo.texto}</p>
          <label className="conta-termo__aceite">
            <input type="checkbox" checked={aceite} onChange={(evento) => setAceite(evento.target.checked)} required />
            <span>Li e aceito o termo de uso (versão {termo.versao}).</span>
          </label>
          <button className="botao botao--principal" type="submit" disabled={!aceite || enviando}>
            Aceitar termo e continuar
          </button>
        </form>
      ) : erro === undefined && <p role="status">Verificando sua conta…</p>}
      {erro !== undefined && <AvisoErro erro={erro} />}
      {(termo || erro !== undefined) && (
        <div className="acoes">
          <Link className="botao" href="/conta/gerenciar">Gerenciar conta</Link>
          {erro !== undefined && <Link className="botao" href="/entrar">Voltar para entrar</Link>}
        </div>
      )}
    </main>
  );
}
