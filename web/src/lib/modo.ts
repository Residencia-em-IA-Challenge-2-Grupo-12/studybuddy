/** `NEXT_PUBLIC_API_MODE` escolhe o transporte da camada de API.
 *  O padrão é `real`: a ausência da variável usa a API FastAPI. O modo `mock` só ativa com configuração explícita. */
export type Modo = "mock" | "real";

export const MODO: Modo = process.env.NEXT_PUBLIC_API_MODE === "mock" ? "mock" : "real";
