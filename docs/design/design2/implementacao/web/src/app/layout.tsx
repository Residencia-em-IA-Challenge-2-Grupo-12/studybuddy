import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { FluxoProvider } from "@/modules/fluxo/FluxoProvider";

import { SiteHeader } from "./SiteHeader";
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
    <html lang="pt-BR" suppressHydrationWarning>
      <body>
        <script
          dangerouslySetInnerHTML={{
            __html:
              "try{var t=localStorage.getItem('studybuddy.tema');if(t==='claro'||t==='escuro')document.documentElement.dataset.tema=t;}catch(e){}",
          }}
        />
        <a className="pular" href="#conteudo">
          Pular para o conteúdo
        </a>
        <FluxoProvider>
          <SiteHeader />
          <div id="conteudo" tabIndex={-1}>
            {children}
          </div>
        </FluxoProvider>
      </body>
    </html>
  );
}
