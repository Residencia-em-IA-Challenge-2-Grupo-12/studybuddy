import type { ReactNode } from "react";

import { AcessoJornada } from "@/modules/fluxo/components/AcessoJornada";

export default function LayoutFluxo({ children }: { children: ReactNode }) {
  return <AcessoJornada>{children}</AcessoJornada>;
}
