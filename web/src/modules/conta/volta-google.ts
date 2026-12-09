import { destinoInterno } from "@/lib/destino";

const CHAVE = "studybuddy.google.volta";

export function guardarVoltaGoogle(volta: string) {
  try { sessionStorage.setItem(CHAVE, destinoInterno(volta)); } catch { /* Usa o destino padrão. */ }
}

export function lerVoltaGoogle() {
  try { return sessionStorage.getItem(CHAVE); } catch { return null; }
}

export function limparVoltaGoogle() {
  try { sessionStorage.removeItem(CHAVE); } catch { /* Armazenamento indisponível. */ }
}
