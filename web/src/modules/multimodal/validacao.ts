/** Validação client-side alinhada aos guardrails de arquivo da [6.5] (`api/app/core/config.py`). */

export const LIMITES_ARQUIVO = {
  maxBytes: 10 * 1024 * 1024, // 10 MiB (ARQUIVO_MAX_BYTES)
  maxPaginasPdf: 50, // ARQUIVO_PDF_MAX_PAGINAS (RNF06)
  minLadoPx: 200, // ARQUIVO_IMAGEM_MIN_LADO_PX
  maxPixels: 25_000_000, // 25 MP (ARQUIVO_IMAGEM_MAX_PIXELS)
  limiarConfiancaBaixa: 0.85,
} as const;

export type ValidacaoArquivo =
  | { valido: true; tipo: "pdf" | "imagem"; largura?: number; altura?: number }
  | { valido: false; erro: string };

function comecaCom(bytes: Uint8Array, assinatura: number[]): boolean {
  if (bytes.length < assinatura.length) return false;
  for (let i = 0; i < assinatura.length; i += 1) {
    if (bytes[i] !== assinatura[i]) return false;
  }
  return true;
}

/** A especificação do PDF tolera poucos bytes antes de "%PDF-"; aceitamos só os primeiros 8. */
function pdfNoInicio(bytes: Uint8Array): boolean {
  const texto = new TextDecoder("latin1").decode(bytes.subarray(0, 8));
  return texto.includes("%PDF-");
}

function detectarTipoMagicBytes(bytes: Uint8Array): "pdf" | "imagem" | null {
  if (pdfNoInicio(bytes)) return "pdf";
  // PNG
  if (comecaCom(bytes, [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])) return "imagem";
  // JPEG
  if (comecaCom(bytes, [0xff, 0xd8, 0xff])) return "imagem";
  // WEBP (RIFF....WEBP)
  if (
    bytes.length >= 12 &&
    comecaCom(bytes, [0x52, 0x49, 0x46, 0x46]) &&
    bytes[8] === 0x57 &&
    bytes[9] === 0x45 &&
    bytes[10] === 0x42 &&
    bytes[11] === 0x50
  ) {
    return "imagem";
  }
  return null;
}

function lerDimensoesImagem(file: File): Promise<{ largura: number; altura: number }> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      resolve({ largura: img.naturalWidth, altura: img.naturalHeight });
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("Imagem corrompida ou ilegível."));
    };
    img.src = url;
  });
}

export async function validarArquivoUpload(file: File): Promise<ValidacaoArquivo> {
  if (!file || file.size === 0) {
    return { valido: false, erro: "O arquivo selecionado está vazio." };
  }

  if (file.size > LIMITES_ARQUIVO.maxBytes) {
    const atualMib = (file.size / (1024 * 1024)).toFixed(2);
    const maxMib = (LIMITES_ARQUIVO.maxBytes / (1024 * 1024)).toFixed(0);
    return {
      valido: false,
      erro: `Arquivo grande demais (${atualMib} MiB). O limite máximo é ${maxMib} MiB.`,
    };
  }

  const cabecalho = new Uint8Array(await file.slice(0, 1024).arrayBuffer());
  const tipo = detectarTipoMagicBytes(cabecalho);
  if (!tipo) {
    return {
      valido: false,
      erro: "Tipo de arquivo não suportado pelo conteúdo. Envie apenas PDF ou imagem (PNG, JPEG ou WEBP).",
    };
  }

  if (tipo === "imagem") {
    try {
      const { largura, altura } = await lerDimensoesImagem(file);
      if (largura < LIMITES_ARQUIVO.minLadoPx || altura < LIMITES_ARQUIVO.minLadoPx) {
        return {
          valido: false,
          erro: `Imagem muito pequena (${largura}x${altura}px). Envie uma foto com pelo menos ${LIMITES_ARQUIVO.minLadoPx}px em cada lado.`,
        };
      }
      if (largura * altura > LIMITES_ARQUIVO.maxPixels) {
        return {
          valido: false,
          erro: `Imagem excede o limite de ${(LIMITES_ARQUIVO.maxPixels / 1_000_000).toFixed(0)} megapixels (${largura}x${altura}).`,
        };
      }
      return { valido: true, tipo: "imagem", largura, altura };
    } catch {
      return { valido: false, erro: "Não foi possível ler a imagem. Verifique se o arquivo está íntegro." };
    }
  }

  return { valido: true, tipo: "pdf" };
}
