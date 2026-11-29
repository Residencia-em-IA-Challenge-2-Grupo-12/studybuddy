import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { FluxoProvider } from "@/modules/fluxo/FluxoProvider";

import "./globals.css";

export const metadata: Metadata = {
  title: "StudyBuddy",
  description: "Assistente de estudos que responde a partir de artigos científicos, com as fontes à vista.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="pt-BR">
      <body>
        <FluxoProvider>{children}</FluxoProvider>
      </body>
    </html>
  );
}
