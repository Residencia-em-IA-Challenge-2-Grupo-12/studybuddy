import type { Metadata, Viewport } from "next";
import Script from "next/script";
import type { ReactNode } from "react";

import { SessaoProvider } from "@/modules/conta/SessaoProvider";
import { AppShell } from "@/modules/fluxo/components/AppShell";
import { FluxoProvider } from "@/modules/fluxo/FluxoProvider";

import "./fundamentos.css";
import "./globals.css";

const inicializarTema = `try {
  const tema = localStorage.getItem("studybuddy.tema");
  if (tema === "claro" || tema === "escuro") document.documentElement.dataset.tema = tema;
} catch {}`;

export const metadata: Metadata = {
  title: "StudyBuddy",
  description: "Assistente de estudos que responde a partir de artigos científicos, com as fontes à vista.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="pt-BR" suppressHydrationWarning>
      <body>
        <Script id="studybuddy-tema" strategy="beforeInteractive">{inicializarTema}</Script>
        <SessaoProvider>
          <FluxoProvider><AppShell>{children}</AppShell></FluxoProvider>
        </SessaoProvider>
      </body>
    </html>
  );
}
