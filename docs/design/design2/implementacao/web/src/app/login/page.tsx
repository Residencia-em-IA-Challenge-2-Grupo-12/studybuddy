"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

export default function LoginPage() {
  const router = useRouter();

  const [email, setEmail] = useState("");
  const [senha, setSenha] = useState("");
  const [mostrarSenha, setMostrarSenha] = useState(false);
  const [erro, setErro] = useState(false);
  const [aviso, setAviso] = useState<string | null>(null);

  function enviar(evento: React.FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    if (erro) return;
    router.push("/");
  }

  return (
    <main className="pagina pagina--estreita">
      <header className="cabecalho">
        <h1>Entrar</h1>
        <p className="cabecalho__linha secundario">Bom te ver de novo. Continue de onde parou.</p>
      </header>

      <form className="formulario" onSubmit={enviar}>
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

        <div className="campo">
          <label className="campo__etiqueta" htmlFor="senha">
            Senha
          </label>
          <input
            id="senha"
            type={mostrarSenha ? "text" : "password"}
            className="entrada"
            value={senha}
            onChange={(evento) => setSenha(evento.target.value)}
            autoComplete="current-password"
            minLength={8}
            required
            aria-invalid={erro}
            aria-describedby={erro ? "erro-login" : undefined}
          />
          <div className="acoes">
            <button
              type="button"
              className="botao botao--secundario"
              onClick={() => setMostrarSenha((visivel) => !visivel)}
            >
              {mostrarSenha ? "Ocultar senha" : "Mostrar senha"}
            </button>
            <button
              type="button"
              className="link-botao"
              onClick={() => setAviso("Enviamos um link de recuperação para o seu e-mail (simulado).")}
            >
              Esqueci minha senha
            </button>
          </div>
        </div>

        {erro ? (
          <p className="campo__erro" role="alert" id="erro-login">
            Senha incorreta. Tente de novo ou use “Esqueci minha senha”.
          </p>
        ) : null}

        {aviso ? (
          <p className="aviso-texto" role="status">
            {aviso}
          </p>
        ) : null}

        <div className="acoes">
          <button type="submit" className="botao botao--principal">
            Entrar
          </button>
          <button
            type="button"
            className="botao botao--secundario"
            onClick={() => setErro(true)}
          >
            Simular senha errada
          </button>
        </div>

        <p className="texto-menor secundario auth__rodape">
          Ainda não tem conta? <Link href="/cadastro">Criar uma conta</Link>
        </p>
      </form>
    </main>
  );
}
