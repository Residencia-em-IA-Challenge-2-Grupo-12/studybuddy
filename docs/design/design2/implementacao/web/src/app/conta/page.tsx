"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { useFluxo } from "@/modules/fluxo/FluxoProvider";

const CHAVES = [
  "studybuddy.fluxo.v1",
  "studybuddy.multimodal.acervo.v1",
  "studybuddy.compromissos.v1",
  "studybuddy.cenario",
];

export default function ContaPage() {
  const router = useRouter();
  const { contexto, checkin, materiais, limpar } = useFluxo();

  const dialogo = useRef<HTMLDialogElement>(null);
  const [confirmacao, setConfirmacao] = useState("");

  const podeExcluir = confirmacao.trim().toUpperCase() === "EXCLUIR";

  function exportar() {
    const dados = {
      contexto,
      checkin,
      materiais,
      exportado_em: new Date().toISOString(),
    };
    const blob = new Blob([JSON.stringify(dados, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "studybuddy-dados.json";
    link.click();
    URL.revokeObjectURL(url);
  }

  function excluir() {
    limpar();
    for (const chave of CHAVES) {
      try {
        window.localStorage.removeItem(chave);
      } catch {
        // sem localStorage, o estado em memória já foi limpo
      }
    }
    dialogo.current?.close();
    router.push("/login");
  }

  return (
    <main className="pagina">
      <header className="cabecalho">
        <h1>Sua conta</h1>
        <p className="cabecalho__linha secundario">Dados, consentimento e exclusão.</p>
      </header>

      <div className="conta">
        <section aria-labelledby="titulo-perfil">
          <h2 id="titulo-perfil" className="plano__subtitulo">
            Perfil
          </h2>
          <dl className="conta__lista">
            <div className="conta__linha">
              <dt>Nome</dt>
              <dd>Bob Const</dd>
            </div>
            <div className="conta__linha">
              <dt>E-mail</dt>
              <dd>bob@studybuddy.app</dd>
            </div>
            <div className="conta__linha">
              <dt>Plano</dt>
              <dd>{contexto ? "Fluxo de estudo ativo" : "Nenhum fluxo iniciado"}</dd>
            </div>
          </dl>
          <div className="acoes" style={{ marginTop: "1rem" }}>
            <Link className="botao botao--secundario" href="/login">
              Sair
            </Link>
          </div>
        </section>

        <section aria-labelledby="titulo-dados">
          <h2 id="titulo-dados" className="plano__subtitulo">
            O que fica na sua conta
          </h2>
          <dl className="conta__lista">
            <div className="conta__linha">
              <dt>Rotina e compromissos</dt>
              <dd>Aulas, treino e sono</dd>
            </div>
            <div className="conta__linha">
              <dt>Sono, refeições e cronotipo</dt>
              <dd>{contexto ? contexto.cronotipo : "Ainda não informado"}</dd>
            </div>
            <div className="conta__linha">
              <dt>Materiais e resumos</dt>
              <dd>{materiais?.length ?? 0} materiais no fluxo</dd>
            </div>
            <div className="conta__linha">
              <dt>Check-ins</dt>
              <dd>{checkin ? "Último check-in registrado" : "Nenhum check-in"}</dd>
            </div>
            <div className="conta__linha">
              <dt>Google Calendar</dt>
              <dd>Somente leitura</dd>
            </div>
          </dl>
          <div className="acoes" style={{ marginTop: "1rem" }}>
            <button type="button" className="botao botao--secundario" onClick={exportar}>
              Exportar meus dados
            </button>
          </div>
        </section>

        <section aria-labelledby="titulo-consentimento">
          <h2 id="titulo-consentimento" className="plano__subtitulo">
            Consentimento LGPD
          </h2>
          <p className="texto-menor secundario">
            Ativo. O Google Calendar é acessado somente para leitura; não criamos nem alteramos
            eventos. Você pode revogar o consentimento e apagar os dados abaixo.
          </p>
        </section>

        <section aria-labelledby="titulo-exclusao">
          <h2 id="titulo-exclusao" className="plano__subtitulo">
            Zona de risco
          </h2>
          <p className="texto-menor secundario">
            Apaga sua conta, seu histórico, seus materiais e seu plano. Não pode ser desfeito.
          </p>
          <div className="acoes" style={{ marginTop: "1rem" }}>
            <button
              type="button"
              className="botao botao--secundario"
              onClick={() => dialogo.current?.showModal()}
            >
              Excluir conta e dados
            </button>
          </div>
        </section>
      </div>

      <dialog className="dialogo" ref={dialogo} aria-labelledby="titulo-dialogo">
        <div className="dialogo__corpo">
          <div>
            <h2 id="titulo-dialogo">Excluir conta e dados</h2>
            <p className="texto-menor secundario">
              Esta ação apaga a conta, o histórico de estudo, os materiais enviados, os check-ins e
              o plano. Ela não pode ser desfeita.
            </p>
          </div>

          <label className="campo__etiqueta">
            Digite EXCLUIR para confirmar
            <input
              className="entrada"
              value={confirmacao}
              onChange={(evento) => setConfirmacao(evento.target.value)}
              autoComplete="off"
            />
          </label>

          <div className="dialogo__acoes">
            <button
              type="button"
              className="botao botao--secundario"
              onClick={() => dialogo.current?.close()}
            >
              Cancelar
            </button>
            <button
              type="button"
              className="botao botao--principal"
              disabled={!podeExcluir}
              onClick={excluir}
            >
              Excluir conta e dados
            </button>
          </div>
        </div>
      </dialog>
    </main>
  );
}
