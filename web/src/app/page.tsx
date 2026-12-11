"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { useSessao } from "@/modules/conta/SessaoProvider";

export default function HomeRedirectPage() {
  const router = useRouter();
  const { autenticado } = useSessao();

  useEffect(() => {
    if (autenticado === true) {
      router.replace("/hoje");
    } else if (autenticado === false) {
      router.replace("/entrar");
    }
  }, [autenticado, router]);

  return (
    <main className="pagina">
      <p role="status">Carregando StudyBuddy…</p>
    </main>
  );
}
