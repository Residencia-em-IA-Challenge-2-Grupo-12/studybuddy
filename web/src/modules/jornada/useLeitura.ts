"use client";

import { useCallback, useEffect, useState } from "react";

type Leitura<T> = { dados?: T; erro?: string };

export function mensagemErro(erro: unknown) {
  return erro instanceof Error ? erro.message : "Não foi possível concluir a operação.";
}

export function useLeitura<T>(carregar: () => Promise<T>) {
  const [versao, setVersao] = useState(0);
  const [resultado, setResultado] = useState<{ origem: typeof carregar; versao: number; valor: Leitura<T> }>();
  const recarregar = useCallback(() => setVersao((atual) => atual + 1), []);

  useEffect(() => {
    let ativo = true;
    carregar().then(
      (dados) => { if (ativo) setResultado({ origem: carregar, versao, valor: { dados } }); },
      (erro: unknown) => { if (ativo) setResultado({ origem: carregar, versao, valor: { erro: mensagemErro(erro) } }); },
    );
    return () => { ativo = false; };
  }, [carregar, versao]);

  const atual = resultado?.origem === carregar ? resultado : undefined;
  return { dados: atual?.valor.dados, erro: atual?.versao === versao ? atual?.valor.erro : undefined, recarregar };
}
