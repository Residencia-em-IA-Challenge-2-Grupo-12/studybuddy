/* Gera studybuddy2.html a partir do app design2 em execução.
   Pré-requisitos: `npm run start -- -p 3100` e Chrome com CDP em 9223.
   Uso: node gerar-studybuddy2.mjs */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const AQUI = path.dirname(fileURLToPath(import.meta.url));
const BASE = "http://localhost:3100";
const CDP = "http://127.0.0.1:9223";
const SAIDA = path.join(AQUI, "studybuddy2.html");

const views = [
  { nome: "assistente-vazio", url: "/", seed: "/tmp/seed-limpo-claro.js" },
  { nome: "assistente-resposta", url: "/", seed: "/tmp/seed-limpo-claro.js", acao: "ferramentas/acao-resultado.js", espera: 1500 },
  { nome: "assistente-erro", url: "/", seed: "/tmp/seed-limpo-claro.js", acao: "ferramentas/acao-erro.js", espera: 1500 },
  { nome: "onboarding", url: "/onboarding", seed: "/tmp/seed-limpo-claro.js" },
  { nome: "check-in", url: "/check-in", seed: "/tmp/seed-claro-contexto.js" },
  { nome: "materiais", url: "/materiais", seed: "/tmp/seed-claro-completo.js" },
  { nome: "upload", url: "/upload", seed: "/tmp/seed-limpo-claro.js" },
  { nome: "upload-revisao", url: "/upload", seed: "/tmp/seed-limpo-claro.js", acao: "ferramentas/acao-fixture.js", espera: 1600 },
  { nome: "plano-normal", url: "/plano", seed: "/tmp/seed-claro-completo.js" },
  { nome: "plano-justificativa", url: "/plano", seed: "/tmp/seed-claro-completo.js", acao: "/tmp/acao-plano-justificativa.js", espera: 700 },
  { nome: "plano-reprovado", url: "/plano", seed: "/tmp/seed-claro-reprovado.js" },
  { nome: "plano-reducao", url: "/plano", seed: "/tmp/seed-claro-reducao.js" },
  { nome: "plano-confirmado", url: "/plano", seed: "/tmp/seed-claro-completo.js", acao: "/tmp/acao-plano-confirmar.js", espera: 700 },
  { nome: "plano-mantido", url: "/plano", seed: "/tmp/seed-claro-reducao.js", acao: "/tmp/acao-plano-manter.js", espera: 700 },
  { nome: "cadastro", url: "/cadastro", seed: "/tmp/seed-limpo-claro.js" },
  { nome: "login", url: "/login", seed: "/tmp/seed-limpo-claro.js" },
  { nome: "login-erro", url: "/login", seed: "/tmp/seed-limpo-claro.js", acao: "/tmp/acao-login-erro.js", espera: 500 },
  { nome: "conta", url: "/conta", seed: "/tmp/seed-claro-completo.js" },
  { nome: "conta-exclusao", url: "/conta", seed: "/tmp/seed-claro-completo.js", acao: "/tmp/acao-conta-exclusao.js", espera: 500 },
  { nome: "compromissos", url: "/compromissos", seed: "/tmp/seed-limpo-claro.js" },
];

function resolver(caminho) {
  return path.isAbsolute(caminho) ? caminho : path.join(AQUI, caminho);
}

const alvos = await (await fetch(`${CDP}/json/list`)).json();
const pagina = alvos.find((alvo) => alvo.type === "page");
if (!pagina) throw new Error("Nenhuma página no Chrome de depuração.");

const socket = new WebSocket(pagina.webSocketDebuggerUrl);
let sequencia = 0;
const pendentes = new Map();

socket.addEventListener("message", (evento) => {
  const mensagem = JSON.parse(evento.data);
  if (!mensagem.id || !pendentes.has(mensagem.id)) return;
  pendentes.get(mensagem.id)(mensagem);
  pendentes.delete(mensagem.id);
});

await new Promise((resolverAbertura) =>
  socket.addEventListener("open", resolverAbertura, { once: true })
);

function enviar(method, params = {}) {
  return new Promise((resolverEnvio) => {
    const id = ++sequencia;
    pendentes.set(id, resolverEnvio);
    socket.send(JSON.stringify({ id, method, params }));
  });
}

function esperarCarregar() {
  return new Promise((resolverCarga) => {
    const ouvir = (evento) => {
      const mensagem = JSON.parse(evento.data);
      if (mensagem.method !== "Page.loadEventFired") return;
      socket.removeEventListener("message", ouvir);
      setTimeout(resolverCarga, 900);
    };
    socket.addEventListener("message", ouvir);
  });
}

async function avaliar(expressao) {
  const resposta = await enviar("Runtime.evaluate", {
    expression: expressao,
    awaitPromise: true,
    returnByValue: true,
  });
  return resposta.result?.result?.value;
}

await enviar("Page.enable");
await enviar("Runtime.enable");
await enviar("Emulation.setDeviceMetricsOverride", {
  width: 1440,
  height: 900,
  deviceScaleFactor: 1,
  mobile: false,
  screenWidth: 1440,
  screenHeight: 900,
});

const capturadas = {};
let linksCss = [];

for (const view of views) {
  const carregou = esperarCarregar();
  await enviar("Page.navigate", { url: BASE + view.url });
  await carregou;

  if (view.seed) {
    await avaliar(fs.readFileSync(resolver(view.seed), "utf8"));
    const recarregou = esperarCarregar();
    await enviar("Page.reload");
    await recarregou;
  }

  if (view.acao) {
    await avaliar(fs.readFileSync(resolver(view.acao), "utf8"));
    await new Promise((resolverEspera) => setTimeout(resolverEspera, view.espera ?? 900));
  }

  if (linksCss.length === 0) {
    const bruto = await avaliar(
      `JSON.stringify([...document.querySelectorAll('link[rel="stylesheet"]')].map((link) => link.href))`
    );
    linksCss = JSON.parse(bruto || "[]");
  }

  const dados = JSON.parse(
    await avaliar(`JSON.stringify({ title: document.title, html: document.body.innerHTML })`)
  );
  capturadas[view.nome] = dados;
  console.log("capturado", view.nome);
}

let css = "";
for (const href of linksCss) {
  const resposta = await fetch(href);
  css += (await resposta.text()) + "\n";
}

const logo = Buffer.from(
  await (await fetch(BASE + "/studybuddy-simbolo.png")).arrayBuffer()
).toString("base64");

function limparHtml(html) {
  return html
    .replace(/<script\b[\s\S]*?<\/script>/gi, "")
    .replace(/<link\b[^>]*>/gi, "")
    .replace(
      /<img class="site__simbolo"[^>]*>/g,
      '<span class="site__simbolo" role="img" aria-label="StudyBuddy"></span>'
    )
    .replace(/href="\/([^"]*)"/g, (_encontro, rota) => {
      const caminho = rota.replace(/\/$/, "");
      return `href="#/${caminho}"`;
    });
}

for (const nome of Object.keys(capturadas)) {
  capturadas[nome].html = limparHtml(capturadas[nome].html);
}

const mapaMain = `<main class="pagina mapa">
  <header class="cabecalho">
    <h1>Mapa do protótipo</h1>
    <p class="cabecalho__linha secundario">
      Arquivo único do design2. Abra cada tela e estado pelos links; o tema alterna no
      cabeçalho e a impressão do plano usa o botão “Imprimir”.
    </p>
  </header>

  <section>
    <h2 class="plano__subtitulo">Assistente</h2>
    <ul class="lista-simples">
      <li><a href="#/">Assistente vazio</a></li>
      <li><a href="#/assistente?resposta=1">Resposta com fontes e citações</a></li>
      <li><a href="#/assistente?erro=1">Erro técnico</a></li>
    </ul>
  </section>

  <section>
    <h2 class="plano__subtitulo">Fluxo de estudo</h2>
    <ul class="lista-simples">
      <li><a href="#/onboarding">Onboarding</a></li>
      <li><a href="#/check-in">Check-in</a></li>
      <li><a href="#/materiais">Materiais e envio</a></li>
      <li><a href="#/upload">Upload</a></li>
      <li><a href="#/upload?revisao=1">Revisão da extração</a></li>
    </ul>
  </section>

  <section>
    <h2 class="plano__subtitulo">Plano da semana</h2>
    <ul class="lista-simples">
      <li><a href="#/plano">Plano normal</a></li>
      <li><a href="#/plano?estado=justificativa">Justificativa de um bloco</a></li>
      <li><a href="#/plano?estado=reprovado">Plano reprovado</a></li>
      <li><a href="#/plano?estado=reducao">Redução de danos</a></li>
      <li><a href="#/plano?estado=confirmado">Plano confirmado</a></li>
      <li><a href="#/plano?estado=mantido">Plano mantido</a></li>
    </ul>
  </section>

  <section>
    <h2 class="plano__subtitulo">Rotina e conta</h2>
    <ul class="lista-simples">
      <li><a href="#/compromissos">Compromissos</a></li>
      <li><a href="#/cadastro">Cadastro</a></li>
      <li><a href="#/login">Login</a></li>
      <li><a href="#/login?erro=1">Login com senha errada</a></li>
      <li><a href="#/conta">Conta</a></li>
      <li><a href="#/conta?excluir=1">Exclusão de conta</a></li>
    </ul>
  </section>
</main>`;

const baseMapa = capturadas["assistente-vazio"].html.replace(/<main\b[\s\S]*?<\/main>/i, mapaMain);
capturadas.mapa = {
  title: "Mapa do protótipo — StudyBuddy",
  html: baseMapa.replace(/ aria-current="page"/g, ""),
};

const titulos = Object.fromEntries(
  Object.entries(capturadas).map(([nome, view]) => [nome, view.title])
);

Object.assign(titulos, {
  mapa: "Mapa do protótipo — StudyBuddy",
  "assistente-vazio": "Assistente — StudyBuddy",
  "assistente-resposta": "Assistente — resposta com fontes",
  "assistente-erro": "Assistente — erro técnico",
  onboarding: "Onboarding — StudyBuddy",
  "check-in": "Check-in — StudyBuddy",
  materiais: "Materiais — StudyBuddy",
  upload: "Upload — StudyBuddy",
  "upload-revisao": "Revisão da extração — StudyBuddy",
  "plano-normal": "Plano da semana — StudyBuddy",
  "plano-justificativa": "Justificativa do bloco — StudyBuddy",
  "plano-reprovado": "Plano reprovado — StudyBuddy",
  "plano-reducao": "Redução de danos — StudyBuddy",
  "plano-confirmado": "Plano confirmado — StudyBuddy",
  "plano-mantido": "Plano mantido — StudyBuddy",
  cadastro: "Cadastro — StudyBuddy",
  login: "Login — StudyBuddy",
  "login-erro": "Login com senha errada — StudyBuddy",
  conta: "Conta — StudyBuddy",
  "conta-exclusao": "Excluir conta — StudyBuddy",
  compromissos: "Compromissos — StudyBuddy",
});

const titulosJson = JSON.stringify(titulos).replace(/</g, "\\u003c");

const templates = Object.entries(capturadas)
  .map(([nome, view]) => `<template id="view-${nome}">${view.html}</template>`)
  .join("\n");

const estiloExtra = `
#app-root { display: contents; }
#views { display: none; }
.mapa section + section { margin-top: 2rem; }
.site__simbolo {
  background-image: url("data:image/png;base64,${logo}");
  background-size: contain;
  background-repeat: no-repeat;
  background-position: center;
}
`;

const script = `
(function () {
  "use strict";

  var TITULOS = ${titulosJson};
  var appRoot = document.getElementById("app-root");
  var tema = "claro";

  try {
    var salvo = window.localStorage.getItem("studybuddy.tema");
    if (salvo === "claro" || salvo === "escuro") tema = salvo;
    else tema = window.matchMedia("(prefers-color-scheme: dark)").matches ? "escuro" : "claro";
  } catch {
    tema = "claro";
  }

  function aplicarTema(novo) {
    tema = novo;
    document.documentElement.dataset.tema = novo;
    try {
      window.localStorage.setItem("studybuddy.tema", novo);
    } catch {
      /* sem persistência */
    }
    document.querySelectorAll(".site__tema").forEach(function (botao) {
      botao.textContent = novo === "escuro" ? "Tema claro" : "Tema escuro";
    });
  }

  function habilitarBotoes() {
    document.querySelectorAll("button[disabled]").forEach(function (botao) {
      var texto = (botao.textContent || "").trim();
      if (
        texto === "Criar conta" ||
        texto === "Entrar" ||
        texto === "Perguntar" ||
        texto === "Adicionar compromisso" ||
        texto.indexOf("Continuar para") === 0
      ) {
        botao.disabled = false;
      }
    });
  }

  function abrirDialogos() {
    document.querySelectorAll("dialog[open]").forEach(function (dialogo) {
      dialogo.removeAttribute("open");
      try {
        dialogo.showModal();
      } catch {
        dialogo.setAttribute("open", "");
      }
    });
  }

  function resolver(rota, query) {
    if (!rota) {
      if (query.indexOf("resposta") !== -1) return "assistente-resposta";
      if (query.indexOf("erro") !== -1) return "assistente-erro";
      return "assistente-vazio";
    }
    if (rota === "mapa") return "mapa";
    if (rota === "assistente") {
      if (query.indexOf("resposta") !== -1) return "assistente-resposta";
      if (query.indexOf("erro") !== -1) return "assistente-erro";
      return "assistente-vazio";
    }
    if (rota === "plano") {
      if (query.indexOf("justificativa") !== -1) return "plano-justificativa";
      if (query.indexOf("reprovado") !== -1) return "plano-reprovado";
      if (query.indexOf("reducao") !== -1) return "plano-reducao";
      if (query.indexOf("confirmado") !== -1) return "plano-confirmado";
      if (query.indexOf("mantido") !== -1) return "plano-mantido";
      return "plano-normal";
    }
    if (rota === "login" && query.indexOf("erro") !== -1) return "login-erro";
    if (rota === "conta" && query.indexOf("excluir") !== -1) return "conta-exclusao";
    if (rota === "upload" && query.indexOf("revisao") !== -1) return "upload-revisao";
    return rota;
  }

  function render() {
    var bruto = window.location.hash.replace(/^#\\/?/, "");
    var partes = bruto.split("?");
    var rota = partes[0] || "";
    var query = partes.slice(1).join("?");
    var nome = resolver(rota, query);
    var template = document.getElementById("view-" + nome);
    if (!template) {
      nome = "mapa";
      template = document.getElementById("view-mapa");
    }
    if (!template) return;

    appRoot.innerHTML = template.innerHTML;
    document.title = TITULOS[nome] || "StudyBuddy";
    aplicarTema(tema);
    habilitarBotoes();
    abrirDialogos();
    window.scrollTo(0, 0);

    var principal = document.getElementById("conteudo");
    if (principal) {
      principal.setAttribute("tabindex", "-1");
      principal.focus({ preventScroll: true });
    }
  }

  function ir(hash) {
    if (window.location.hash === hash) render();
    else window.location.hash = hash;
  }

  function exportarDados() {
    var dados = JSON.stringify(
      { exportado_em: new Date().toISOString(), prototipo: "studybuddy2" },
      null,
      2
    );
    var blob = new Blob([dados], { type: "application/json" });
    var url = URL.createObjectURL(blob);
    var link = document.createElement("a");
    link.href = url;
    link.download = "studybuddy-dados.json";
    link.click();
    URL.revokeObjectURL(url);
  }

  function mapearBotao(texto, botao) {
    if (texto === "Confirmar plano" || texto === "Aceitar ajuste") return "#/plano?estado=confirmado";
    if (texto === "Manter plano") return "#/plano?estado=mantido";
    if (texto === "Ver redução proposta") return "#/plano?estado=reducao";
    if (texto === "Imprimir") return "print";
    if (texto === "Fechar") return "#/plano";
    if (texto === "Simular senha errada") return "#/login?erro=1";
    if (texto === "Entrar") return "#/";
    if (texto === "Criar conta") return "#/onboarding";
    if (texto === "Perguntar") return "#/assistente?resposta=1";
    if (texto.indexOf("Continuar para o check-in") !== -1) return "#/check-in";
    if (texto.indexOf("Continuar para os materiais") !== -1) return "#/materiais";
    if (texto.indexOf("Continuar para o plano") !== -1) return "#/plano";
    if (texto.indexOf("Selecionar PDF") !== -1 || texto.indexOf("Usar câmera") !== -1) {
      return "#/upload?revisao=1";
    }
    if (texto === "Trocar arquivo") return "#/upload";
    if (texto === "Excluir conta e dados") {
      return botao.closest("dialog") ? "#/login" : "#/conta?excluir=1";
    }
    if (texto === "Cancelar") return "#/conta";
    if (texto === "Mostrar senha" || texto === "Ocultar senha") return "senha";
    if (texto === "Exportar meus dados") return "exportar";
    return null;
  }

  document.addEventListener("click", function (evento) {
    var botao = evento.target.closest ? evento.target.closest("button") : null;
    if (!botao) return;

    if (botao.classList.contains("site__tema")) {
      evento.preventDefault();
      aplicarTema(tema === "escuro" ? "claro" : "escuro");
      return;
    }

    var texto = (botao.textContent || "").trim();

    if (botao.closest(".estados-plano")) {
      evento.preventDefault();
      if (texto === "Redução de danos") ir("#/plano?estado=reducao");
      else if (texto === "Reprovado") ir("#/plano?estado=reprovado");
      else ir("#/plano");
      return;
    }

    if (botao.classList.contains("bloco__botao")) {
      evento.preventDefault();
      ir("#/plano?estado=justificativa");
      return;
    }

    if (texto === "Remover" && botao.closest(".compromisso")) {
      evento.preventDefault();
      botao.closest(".compromisso").remove();
      return;
    }

    if (texto === "Adicionar compromisso") {
      evento.preventDefault();
      var lista = document.querySelector(".compromissos__lista");
      var formulario = botao.closest("form");
      if (!lista || !formulario) return;

      var campos = formulario.querySelectorAll("input, select");
      var titulo = (campos[0] && campos[0].value ? campos[0].value : "").trim();
      if (!titulo) return;

      var dias = campos[1] ? campos[1].value : "Seg a Sex";
      var inicio = campos[2] ? campos[2].value : "08:00";
      var fim = campos[3] ? campos[3].value : "12:00";

      var item = document.createElement("li");
      item.className = "compromisso";
      item.innerHTML =
        '<span class="compromisso__letra" aria-hidden="true"></span>' +
        '<span><span class="compromisso__titulo"></span><br><span class="compromisso__meta"></span></span>' +
        '<button type="button" class="botao botao--secundario">Remover</button>';
      item.querySelector(".compromisso__letra").textContent = titulo.charAt(0).toUpperCase();
      item.querySelector(".compromisso__titulo").textContent = titulo;
      item.querySelector(".compromisso__meta").textContent =
        dias + " · " + inicio + "–" + fim + " · recorrente";
      lista.appendChild(item);

      if (campos[0]) campos[0].value = "";
      return;
    }

    var acao = mapearBotao(texto, botao);
    if (!acao) return;

    evento.preventDefault();

    if (acao === "print") {
      window.print();
      return;
    }

    if (acao === "exportar") {
      exportarDados();
      return;
    }

    if (acao === "senha") {
      var entrada = document.getElementById("senha");
      if (entrada) {
        var mostrar = entrada.type === "password";
        entrada.type = mostrar ? "text" : "password";
        botao.textContent = mostrar ? "Ocultar senha" : "Mostrar senha";
      }
      return;
    }

    ir(acao);
  });

  window.addEventListener("hashchange", render);

  if (!window.location.hash) {
    window.location.hash = "#/mapa";
  } else {
    render();
  }
})();
`;

const html = `<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>StudyBuddy — design2</title>
  <style>
${css}
${estiloExtra}
  </style>
</head>
<body>
  <div id="app-root"></div>
  <div id="views">
${templates}
    <template id="view-mapa">${capturadas.mapa.html}</template>
  </div>
  <script>
${script}
  </script>
</body>
</html>
`;

fs.writeFileSync(SAIDA, html);
console.log("studybuddy2.html gerado:", (html.length / 1024).toFixed(1) + " KB");
socket.close();
