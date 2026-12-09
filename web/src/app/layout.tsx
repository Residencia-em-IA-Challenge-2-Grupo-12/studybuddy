import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { AppShell } from "@/modules/fluxo/components/AppShell";

import "./globals.css";
import "./bancada.css";

export const metadata: Metadata = {
  title: "StudyBuddy",
  description: "Sua bancada de estudos, com planejamento, agenda e check-ins.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="pt-BR" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: `
          try {
            const tema = localStorage.getItem("studybuddy.tema");
            if (tema === "claro" || tema === "escuro") document.documentElement.dataset.tema = tema;
          } catch {}
        ` }} />
      </head>
      <body>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
