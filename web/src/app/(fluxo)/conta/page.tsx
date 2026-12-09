import { ContaPainel } from "@/modules/conta/components/ContaPainel";

export default function ContaPage() {
  return (
    <main id="conteudo" tabIndex={-1} className="pagina pilha">
      <header><h1>Minha conta</h1></header>
      <ContaPainel />
    </main>
  );
}
