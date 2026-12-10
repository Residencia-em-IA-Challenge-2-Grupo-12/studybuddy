"use client";

import { PassoShell, PASSOS } from "@/modules/fluxo/components/PassoShell";
import { MateriaisForm } from "@/modules/materiais/components/MateriaisForm";

export default function MateriaisPage() {
  return (
    <PassoShell numero={2} titulo={PASSOS[2].titulo} largura="larga">
      <MateriaisForm />
    </PassoShell>
  );
}
