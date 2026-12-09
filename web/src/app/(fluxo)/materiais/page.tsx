import Link from "next/link";
import { MateriaisForm } from "@/modules/materiais/components/MateriaisForm";

export default function MateriaisPage() {
  return (
    <main id="conteudo" tabIndex={-1} className="pagina">
      <header className="titulo-acoes">
        <h1>Materiais</h1>
        <Link className="botao botao--principal" href="/upload">Enviar PDF ou imagem</Link>
      </header>
      <MateriaisForm />
    </main>
  );
}
