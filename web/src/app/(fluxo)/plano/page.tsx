import { PlanoSemana } from "@/modules/plano/components/PlanoSemana";

export default function PlanoPage() {
  return (
    <main id="conteudo" tabIndex={-1} className="pagina pagina--bancada pilha">
      <header>
        <h1>Planejamento</h1>
        <p className="secundario">Revise a semana e confirme os horários que funcionam para você.</p>
      </header>
      <PlanoSemana />
    </main>
  );
}
