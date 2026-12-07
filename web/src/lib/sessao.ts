const CHAVE = "studybuddy.sessao";
export const SESSAO_ENCERRADA = "studybuddy.sessao.encerrada";
const SESSAO_ALTERADA = "studybuddy.sessao.alterada";

export type Sessao = {
  estudante_id: string;
  token: string;
  tipo: "Bearer";
  expira_em?: string;
  consentimento_lgpd_pendente?: boolean;
};

export type SessaoRecebida = Omit<Sessao, "tipo"> & { tipo?: "Bearer" };

let emMemoria: Sessao | null | undefined;

function ler(tipo: "sessionStorage" | "localStorage"): Sessao | null {
  try {
    const bruto = window[tipo].getItem(CHAVE);
    if (!bruto) return null;
    const dados = JSON.parse(bruto) as Partial<SessaoRecebida> | null;
    if (
      typeof dados?.estudante_id === "string" && dados.estudante_id &&
      typeof dados.token === "string" && dados.token &&
      (dados.tipo === "Bearer" || dados.tipo === undefined)
    ) {
      return { ...dados, estudante_id: dados.estudante_id, token: dados.token, tipo: "Bearer" };
    }
  } catch {
    // Algumas configurações do navegador bloqueiam o acesso ao armazenamento.
  }
  return null;
}

function persistir(sessao: Sessao | null) {
  emMemoria = sessao;
  try {
    if (sessao) window.sessionStorage.setItem(CHAVE, JSON.stringify(sessao));
    else window.sessionStorage.removeItem(CHAVE);
  } catch {
    // A sessão continua disponível em memória nesta aba.
  }
  try {
    window.localStorage.removeItem(CHAVE);
  } catch {
    // O navegador pode bloquear localStorage separadamente.
  }
}

function vigente(sessao: Sessao | null): Sessao | null {
  return sessao && (sessao.expira_em === undefined || Date.parse(sessao.expira_em) > Date.now()) ? sessao : null;
}

export function obterSessao(): Sessao | null {
  if (typeof window === "undefined") return null;
  if (emMemoria === undefined) {
    const atual = ler("sessionStorage");
    const legada = ler("localStorage");
    const conflito = atual && legada && atual.estudante_id !== legada.estudante_id;
    persistir(conflito ? null : vigente(atual ?? legada));
  }
  const sessao = vigente(emMemoria ?? null);
  if (sessao !== emMemoria) persistir(sessao);
  return sessao;
}

export function guardarSessao(sessao: SessaoRecebida | null) {
  if (typeof window === "undefined") return;
  persistir(sessao ? { ...sessao, tipo: "Bearer" } : null);
  window.dispatchEvent(new Event(SESSAO_ALTERADA));
  if (!sessao) window.dispatchEvent(new Event(SESSAO_ENCERRADA));
}

export const sessaoAtual = obterSessao;
export const salvarSessao = (sessao: SessaoRecebida) => guardarSessao(sessao);
export const limparSessao = () => guardarSessao(null);

export function assinarSessao(atualizar: () => void) {
  window.addEventListener(SESSAO_ALTERADA, atualizar);
  return () => window.removeEventListener(SESSAO_ALTERADA, atualizar);
}
