"use client";

import { CheckinForm } from "@/modules/checkin/components/CheckinForm";
import { PassoShell, PASSOS } from "@/modules/fluxo/components/PassoShell";

export default function CheckInPage() {
  return (
    <PassoShell
      numero={1}
      titulo={PASSOS[1].titulo}
    >
      <CheckinForm />
    </PassoShell>
  );
}
