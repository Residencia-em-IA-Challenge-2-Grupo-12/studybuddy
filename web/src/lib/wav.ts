/** Amostras PCM do microfone -> WAV mono de 16 bits, o formato que a API aceita. */
export function wav(item: { partes: Float32Array[]; amostras: number }, taxa: number) {
  const dados = new DataView(new ArrayBuffer(44 + item.amostras * 2));
  function texto(posicao: number, valor: string) {
    for (let i = 0; i < valor.length; i++) dados.setUint8(posicao + i, valor.charCodeAt(i));
  }
  texto(0, "RIFF");
  dados.setUint32(4, dados.byteLength - 8, true);
  texto(8, "WAVE");
  texto(12, "fmt ");
  dados.setUint32(16, 16, true);
  dados.setUint16(20, 1, true);
  dados.setUint16(22, 1, true);
  dados.setUint32(24, taxa, true);
  dados.setUint32(28, taxa * 2, true);
  dados.setUint16(32, 2, true);
  dados.setUint16(34, 16, true);
  texto(36, "data");
  dados.setUint32(40, dados.byteLength - 44, true);
  let posicao = 44;
  for (const parte of item.partes) {
    for (const amostra of parte) {
      dados.setInt16(posicao, Math.round(Math.max(-1, Math.min(1, amostra)) * 32767), true);
      posicao += 2;
    }
  }
  return new Blob([dados], { type: "audio/wav" });
}
