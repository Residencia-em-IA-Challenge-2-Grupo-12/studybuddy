import { Compromissos } from "@/modules/compromissos/Compromissos";

export default function CompromissosPage() {
  return (
    <main id="conteudo" tabIndex={-1} className="pagina pilha">
      <header><h1>Compromissos</h1><p className="secundario">Reserve aulas, trabalho e outros horários que seu plano precisa respeitar.</p></header>
      <Compromissos />
    </main>
  );
}
