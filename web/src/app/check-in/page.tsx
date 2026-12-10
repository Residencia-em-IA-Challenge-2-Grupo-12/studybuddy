"use client";

import { useEffect, useState } from "react";

import { ApiError, ehCancelamento } from "@/lib/api";
import { MODO } from "@/lib/modo";
import { CheckinForm } from "@/modules/checkin/components/CheckinForm";
import { useFluxo } from "@/modules/fluxo/FluxoProvider";
import { AvisoErro } from "@/modules/fluxo/components/AvisoErro";
import { PassoShell, PASSOS } from "@/modules/fluxo/components/PassoShell";
import { consultarPerfil } from "@/modules/onboarding/service";

export default function CheckInPage() {
  const { contexto, hidratado } = useFluxo();
  const [perfil, setPerfil] = useState<"consultando" | "pronto" | "ausente" | "erro">("consultando");
  const [erroPerfil, setErroPerfil] = useState<unknown>();
  const [tentativa, setTentativa] = useState(0);

  useEffect(() => {
    if (!hidratado || contexto || MODO !== "real") return;
    const controle = new AbortController();
    consultarPerfil(controle.signal)
      .then(() => {
        if (!controle.signal.aborted) {
          setErroPerfil(undefined);
          setPerfil("pronto");
        }
      })
      .catch((falha: unknown) => {
        if (controle.signal.aborted || ehCancelamento(falha)) return;
        if (falha instanceof ApiError && falha.status === 404) {
          setErroPerfil(undefined);
          setPerfil("ausente");
        } else {
          setErroPerfil(falha);
          setPerfil("erro");
        }
      });
    return () => controle.abort();
  }, [contexto, hidratado, tentativa]);

  const pronto = Boolean(contexto) || perfil === "pronto";
  const faltando = !pronto && (MODO === "mock" || perfil === "ausente");

  return (
    <PassoShell
      numero={1}
      titulo={PASSOS[1].titulo}
      faltando={faltando ? { rotulo: "onboarding", href: "/onboarding" } : null}
    >
      {pronto ? <CheckinForm /> : perfil === "erro" ? (
        <AvisoErro
          titulo="Não foi possível consultar seu perfil"
          erro={erroPerfil}
          mensagem="Não foi possível consultar seu perfil."
          tentarNovamente={() => {
            setPerfil("consultando");
            setTentativa(tentativa + 1);
          }}
        />
      ) : <p role="status">Consultando seu perfil…</p>}
    </PassoShell>
  );
}
