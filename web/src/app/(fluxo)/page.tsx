import { Bancada } from "@/modules/bancada/Bancada";

export default function HojePage() {
  return (
    <main id="conteudo" tabIndex={-1} className="pagina pagina--bancada pilha">
      <header><h1>Hoje</h1></header>
      <Bancada />
    </main>
  );
}
