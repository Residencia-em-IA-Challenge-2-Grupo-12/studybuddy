"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

export default function CadastroPage() {
  const router = useRouter();

  const [nome, setNome] = useState("");
  const [email, setEmail] = useState("");
  const [senha, setSenha] = useState("");
  const [confirmar, setConfirmar] = useState("");
  const [consentimento, setConsentimento] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  const pronto =
    nome.trim() !== "" &&
    email.trim() !== "" &&
    senha.length >= 8 &&
    confirmar.length >= 8 &&
    consentimento;

  function enviar(evento: React.FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    if (!pronto) return;

    if (senha !== confirmar) {
      setErro("As duas senhas precisam ser iguais.");
      return;
    }

    setErro(null);
    router.push("/onboarding");
  }

  return (
    <main className="pagina pagina--estreita">
      <header className="cabecalho">
        <h1>Crie sua conta</h1>
        <p className="cabecalho__linha secundario">
          Leva menos de um minuto. Você ajusta o resto depois, no seu ritmo.
        </p>
      </header>

      <form className="formulario" onSubmit={enviar}>
        <label className="campo__etiqueta">
          Nome
          <input
            className="entrada"
            value={nome}
            onChange={(evento) => setNome(evento.target.value)}
            autoComplete="name"
            required
          />
        </label>

        <label className="campo__etiqueta">
          E-mail
          <input
            type="email"
            className="entrada"
            value={email}
            onChange={(evento) => setEmail(evento.target.value)}
            autoComplete="email"
            required
          />
        </label>

        <label className="campo__etiqueta">
          Senha
          <input
            type="password"
            className="entrada"
            value={senha}
            onChange={(evento) => setSenha(evento.target.value)}
            autoComplete="new-password"
            minLength={8}
            required
          />
        </label>

        <label className="campo__etiqueta">
          Confirmar senha
          <input
            type="password"
            className="entrada"
            value={confirmar}
            onChange={(evento) => setConfirmar(evento.target.value)}
            autoComplete="new-password"
            minLength={8}
            required
          />
        </label>

        <label className="consentimento">
          <input
            type="checkbox"
            checked={consentimento}
            onChange={(evento) => setConsentimento(evento.target.checked)}
            required
          />
          <span>
            Concordo com o uso dos meus dados de rotina, sono, refeições e compromissos para
            montar meu planejamento (LGPD). Posso exportar ou apagar tudo quando quiser.
          </span>
        </label>

        <details className="consentimento__detalhe">
          <summary>Ler o texto completo do consentimento</summary>
          <p>
            O StudyBuddy trata seus dados de rotina, sono, refeições e compromissos para montar o
            ciclo semanal e ajustar o plano. Os dados ficam vinculados à sua conta, não são
            vendidos e podem ser exportados ou apagados na tela de Conta. O Google Calendar é
            acessado somente para leitura: não criamos nem alteramos eventos. Você pode revogar
            este consentimento a qualquer momento; a revogação encerra o tratamento e permite
            apagar os dados.
          </p>
        </details>

        {erro ? (
          <p className="campo__erro" role="alert">
            {erro}
          </p>
        ) : null}

        <div className="acoes">
          <button type="submit" className="botao botao--principal" disabled={!pronto}>
            Criar conta
          </button>
        </div>

        <p className="texto-menor secundario auth__rodape">
          Já tem conta? <Link href="/login">Entrar</Link>
        </p>
      </form>
    </main>
  );
}
