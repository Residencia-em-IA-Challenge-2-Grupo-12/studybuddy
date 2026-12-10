import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "Página não encontrada · StudyBuddy" };

export default function NaoEncontrada() {
  return (
    <main className="pagina">
      <h1>Página não encontrada</h1>
      <p className="secundario">O endereço pode ter mudado ou nunca ter existido.</p>
      <div className="acoes">
        <Link className="botao botao--principal" href="/">Voltar ao início</Link>
      </div>
    </main>
  );
}
