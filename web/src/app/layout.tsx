import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "@/modules/multimodal/multimodal.css";

export const metadata: Metadata = {
  title: "StudyBuddy — Upload e Confirmação Multimodal",
  description: "Envio de PDFs e fotos de horários com revisão por evidência antes de gravar no acervo.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="pt-BR">
      <body>{children}</body>
    </html>
  );
}
