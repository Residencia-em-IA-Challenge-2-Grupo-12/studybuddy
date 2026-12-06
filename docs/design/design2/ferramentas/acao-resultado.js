(() => {
  const fixture = {
    pipeline: "classico",
    pergunta: "Trabalho 8 horas por dia e tenho 2 horas livres à noite. Como encaixo o estudo?",
    resposta:
      "Duas horas por noite rendem mais em blocos curtos e definidos do que em uma sessão única. Comece com 50 minutos de estudo e 10 de pausa, e escolha um único objetivo por bloco. O primeiro bloco deve cair no seu pico de energia, logo depois do jantar, quando a fadiga ainda não acumulou. [Fonte: artigo_03_gestao_do_tempo.txt]\n\nSe a semana apertar, reduza o bloco para 25 minutos em vez de empurrar o estudo para mais tarde. A constância vale mais do que a duração. [Fonte: artigo_07_metacognicao.txt]",
    fontes: ["artigo_03_gestao_do_tempo.txt", "artigo_07_metacognicao.txt"],
    d1: 0.42,
    barrada_pelo_porteiro: false,
    chamadas_llm: 1,
    diagnostico: {
      problema_principal: "falta_de_tempo",
      objetivo: "encaixar o estudo na rotina",
      restricoes: { tempo_disponivel: "2 horas por noite", prazo: "não especificado" },
      tipo_resposta: "plano",
      consultas: ["como estudar com pouco tempo", "pomodoro à noite"],
      falhou: false,
    },
    verificacao: { citadas: ["artigo_03", "artigo_07"], fora_do_contexto: [], sem_citacao: false },
    latencia_s: 3.2,
    rastro: [
      { agente: "Triagem", acao: "classificou o pedido", detalhe: "plano de estudo", segundos: 0.4 },
      { agente: "Pesquisa", acao: "buscou na base", detalhe: "2 trechos recuperados", segundos: 0.8 },
      { agente: "Redação", acao: "escreveu a resposta", detalhe: "560 caracteres", segundos: 2.0 },
    ],
  };
  const original = window.fetch;
  window.fetch = (input, init) => {
    const url = typeof input === "string" ? input : input.url;
    if (url.includes("/assistente/perguntar")) {
      return Promise.resolve(new Response(JSON.stringify(fixture), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }));
    }
    return original(input, init);
  };
  const campo = document.querySelector("#pergunta");
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
  setter.call(campo, "Trabalho 8 horas por dia e tenho 2 horas livres à noite. Como encaixo o estudo?");
  campo.dispatchEvent(new Event("input", { bubbles: true }));
  campo.closest("form").requestSubmit();
})();
