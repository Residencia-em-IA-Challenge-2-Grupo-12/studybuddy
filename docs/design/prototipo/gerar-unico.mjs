/* Gera studybuddy.html: um único arquivo com CSS, JS, telas, logos e fontes embutidos.
   Uso: node gerar-unico.mjs */

import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const AQUI = path.dirname(fileURLToPath(import.meta.url));

const paginas = [
  "index",
  "login",
  "cadastro",
  "onboarding",
  "hoje",
  "check-in",
  "materiais",
  "compromissos",
  "plano",
  "assistente",
  "conta",
  "gerenciar-conta",
  "editar-perfil",
  "ciclo",
  "bem-estar",
  "00-fundamentos",
];

function ler(nome) {
  return readFileSync(path.join(AQUI, nome), "utf8");
}

function atributos(texto) {
  const mapa = {};
  const re = /([^\s=]+)(?:\s*=\s*"([^"]*)")?/g;
  let encontro;
  while ((encontro = re.exec(texto))) {
    if (!encontro[1] || encontro[1] === "/") continue;
    mapa[encontro[1]] = encontro[2] === undefined ? true : encontro[2];
  }
  return mapa;
}

function reescreverLinks(html, nome) {
  html = html.replace(
    /href="([a-z0-9-]+)\.html(\?[^"]*)?"/gi,
    function (encontro, view, query) {
      return 'href="#/' + view + (query || "") + '"';
    }
  );
  html = html.replace(/href="\?([^"]*)"/g, function (encontro, query) {
    return 'href="#/' + nome + "?" + query + '"';
  });
  return html;
}

function trocarLogos(html) {
  return html
    .replace(
      /<img class="marca__logo marca__logo--claro"[^>]*>/g,
      '<span class="marca__logo marca__logo--claro" role="img" aria-label="StudyBuddy"></span>'
    )
    .replace(
      /<img class="marca__logo marca__logo--escuro"[^>]*>/g,
      '<span class="marca__logo marca__logo--escuro" role="img" aria-label="StudyBuddy"></span>'
    );
}

const views = {};
const attrs = {};
const titulos = {};

for (const nome of paginas) {
  const html = ler(nome + ".html");
  const body = html.match(/<body([^>]*)>([\s\S]*?)<\/body>/i);
  if (!body) throw new Error("Sem <body> em " + nome + ".html");

  attrs[nome] = atributos(body[1]);
  titulos[nome] =
    (html.match(/<title>([\s\S]*?)<\/title>/i) || [])[1] || "StudyBuddy";

  views[nome] = reescreverLinks(
    trocarLogos(body[2].replace(/<script\b[\s\S]*?<\/script>/gi, "")),
    nome
  );
}

const inicial = views.index;
const templates = paginas
  .filter((nome) => nome !== "index")
  .map((nome) => `<template id="view-${nome}">${views[nome]}</template>`)
  .join("\n");

let appJs = trocarLogos(ler("app.js"));
appJs = appJs.replace(/\?passo=/g, "#/onboarding?passo=");
appJs = appJs.replace(/(["'])([a-z0-9-]+)\.html\1/g, "$1#/$2$1");
appJs = appJs.replace(
  "return new URLSearchParams(window.location.search).get(nome);",
  "var busca = window.__queryRota || window.location.search;\n      return new URLSearchParams(busca).get(nome);"
);

const css = ler("estilo.css");
const logoClaro = readFileSync(
  path.join(AQUI, "marca/logo-horizontal-claro.png")
).toString("base64");
const logoEscuro = readFileSync(
  path.join(AQUI, "marca/logo-horizontal-escuro.png")
).toString("base64");

const fonte = (nome) =>
  readFileSync(path.join(AQUI, "fontes", nome)).toString("base64");

const intervaloLatino =
  "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD";
const intervaloLatinoExt =
  "U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, U+0329, U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C4, U+2113, U+2C60-2C7F, U+A720-A7FF";

const cssFontes = `
/* Instrument Sans e Manrope — SIL Open Font License 1.1 — Google Fonts.
   Fontes embutidas para o arquivo único. */
@font-face {
  font-family: "Instrument Sans";
  font-style: normal;
  font-weight: 400 700;
  font-stretch: 100%;
  font-display: swap;
  src: url(data:font/woff2;base64,${fonte("instrument-sans-latin.woff2")}) format("woff2");
  unicode-range: ${intervaloLatino};
}

@font-face {
  font-family: "Instrument Sans";
  font-style: normal;
  font-weight: 400 700;
  font-stretch: 100%;
  font-display: swap;
  src: url(data:font/woff2;base64,${fonte("instrument-sans-latin-ext.woff2")}) format("woff2");
  unicode-range: ${intervaloLatinoExt};
}

@font-face {
  font-family: "Manrope";
  font-style: normal;
  font-weight: 500 800;
  font-stretch: 100%;
  font-display: swap;
  src: url(data:font/woff2;base64,${fonte("manrope-latin.woff2")}) format("woff2");
  unicode-range: ${intervaloLatino};
}

@font-face {
  font-family: "Manrope";
  font-style: normal;
  font-weight: 500 800;
  font-stretch: 100%;
  font-display: swap;
  src: url(data:font/woff2;base64,${fonte("manrope-latin-ext.woff2")}) format("woff2");
  unicode-range: ${intervaloLatinoExt};
}
`;

const cssLogos = `
/* Logos embutidos para o arquivo único. */
:root {
  --logo-claro: url("data:image/png;base64,${logoClaro}");
  --logo-escuro: url("data:image/png;base64,${logoEscuro}");
}

.marca__logo {
  display: inline-block;
  width: 153px;
  height: 38px;
  background-image: var(--logo-claro);
  background-repeat: no-repeat;
  background-position: center;
  background-size: contain;
}

.auth__painel .marca__logo {
  width: 201px;
  height: 50px;
}

.marca__logo--claro {
  background-image: var(--logo-claro);
}

.marca__logo--escuro {
  display: none;
  background-image: var(--logo-escuro);
}

:root[data-tema="escuro"] .marca__logo--claro {
  display: none;
}

:root[data-tema="escuro"] .marca__logo--escuro {
  display: inline-block;
}

@media (prefers-color-scheme: dark) {
  :root:not([data-tema="claro"]) .marca__logo--claro {
    display: none;
  }

  :root:not([data-tema="claro"]) .marca__logo--escuro {
    display: inline-block;
  }
}
`;

const attrsJson = JSON.stringify(attrs).replace(/</g, "\\u003c");
const titulosJson = JSON.stringify(titulos).replace(/</g, "\\u003c");

const routerJs = `
(function () {
  "use strict";

  var ATTRS = ${attrsJson};
  var TITULOS = ${titulosJson};
  var appRoot = document.getElementById("app-root");
  var inicial = appRoot.innerHTML;
  var rotaAtual = "index";

  function anunciar(texto) {
    var regiao = document.getElementById("router-anuncio");
    if (!regiao) {
      regiao = document.createElement("p");
      regiao.id = "router-anuncio";
      regiao.className = "somente-leitor";
      regiao.setAttribute("aria-live", "polite");
      document.body.appendChild(regiao);
    }
    regiao.textContent = texto;
  }

  function limparBody() {
    Array.prototype.slice.call(document.body.attributes).forEach(function (attr) {
      if (attr.name.indexOf("data-") === 0) {
        document.body.removeAttribute(attr.name);
      }
    });
  }

  function aplicarBody(mapa) {
    limparBody();
    document.body.className = mapa && mapa.class ? mapa.class : "";
    if (!mapa) return;
    Object.keys(mapa).forEach(function (chave) {
      if (chave === "class") return;
      var valor = mapa[chave];
      if (valor === true) document.body.setAttribute(chave, "");
      else document.body.setAttribute(chave, valor);
    });
  }

  function htmlDaView(nome) {
    if (nome === "index") return inicial;
    var template = document.getElementById("view-" + nome);
    return template ? template.innerHTML : null;
  }

  function render(nome, query) {
    if (!ATTRS[nome]) nome = "index";
    var html = htmlDaView(nome);
    if (html === null) {
      nome = "index";
      html = inicial;
    }

    aplicarBody(ATTRS[nome]);
    appRoot.innerHTML = html;
    document.title = TITULOS[nome] || "StudyBuddy";
    window.__queryRota = query ? "?" + query : "";
    rotaAtual = nome;

    if (window.StudyBuddy && typeof window.StudyBuddy.iniciar === "function") {
      window.StudyBuddy.iniciar();
    }

    window.scrollTo(0, 0);

    var principal = document.getElementById("conteudo");
    if (principal) {
      principal.setAttribute("tabindex", "-1");
      principal.focus({ preventScroll: true });
    }

    anunciar(document.title);
  }

  function lerHash() {
    var bruto = window.location.hash.replace(/^#\\/?/, "");
    var partes = bruto.split("?");
    return {
      view: partes[0] || "index",
      query: partes.slice(1).join("?"),
    };
  }

  function irPara(nome, query) {
    var hash = "#/" + nome + (query ? "?" + query : "");
    if (window.location.hash === hash) render(nome, query);
    else window.location.hash = hash;
  }

  function rotaDoLink(link) {
    var href = link.getAttribute("href");
    if (!href) return null;
    if (/^(mailto:|tel:|javascript:)/i.test(href)) return null;

    if (href.indexOf("#/") === 0) {
      var partesHash = href.slice(2).split("?");
      return {
        view: partesHash[0] || rotaAtual,
        query: partesHash.slice(1).join("?"),
      };
    }

    if (href.charAt(0) === "#") return null;
    if (href.charAt(0) === "?") {
      return { view: rotaAtual, query: href.slice(1) };
    }

    var url;
    try {
      url = new URL(href, window.location.href);
    } catch (erro) {
      return null;
    }

    if (url.origin !== window.location.origin) return null;
    var encontro = url.pathname.match(/([^/]+)\\.html$/i);
    if (!encontro) return null;
    return {
      view: encontro[1],
      query: url.search.replace(/^\\?/, ""),
    };
  }

  document.addEventListener("click", function (evento) {
    if (evento.defaultPrevented || evento.button !== 0) return;
    if (evento.metaKey || evento.ctrlKey || evento.shiftKey || evento.altKey) {
      return;
    }

    var link = evento.target.closest ? evento.target.closest("a") : null;
    if (!link) return;
    if (link.target === "_blank" || link.hasAttribute("download")) return;

    var rota = rotaDoLink(link);
    if (!rota) return;

    evento.preventDefault();
    irPara(rota.view, rota.query);
  });

  document.addEventListener("submit", function (evento) {
    if (evento.defaultPrevented) return;

    var form = evento.target;
    if (!form.matches || !form.matches('form[action$=".html"]')) return;
    if ((form.method || "get").toLowerCase() !== "get") return;

    var acao = form.getAttribute("action");
    if (!acao) return;

    var url;
    try {
      url = new URL(acao, window.location.href);
    } catch (erro) {
      return;
    }

    var encontro = url.pathname.match(/([^/]+)\\.html$/i);
    if (!encontro) return;

    evento.preventDefault();
    irPara(encontro[1], url.search.replace(/^\\?/, ""));
  });

  window.addEventListener("hashchange", function () {
    var rota = lerHash();
    render(rota.view, rota.query);
  });

  function iniciarRota() {
    var rota = lerHash();
    if (rota.view !== "index" || rota.query) {
      render(rota.view, rota.query);
    } else {
      aplicarBody(ATTRS.index);
      document.title = TITULOS.index || document.title;
      rotaAtual = "index";
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", iniciarRota);
  } else {
    iniciarRota();
  }
})();
`;

const saida = `<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>${titulos.index}</title>
  <style>
${cssFontes}
${css}
${cssLogos}
  </style>
</head>
<body class="${attrs.index.class || ""}">
  <!-- Gerado por gerar-unico.mjs. Edite as páginas originais e regere. -->
  <div id="app-root">${inicial}</div>

  <div id="views" hidden>
${templates}
  </div>

  <script>
${appJs}
  </script>
  <script>
${routerJs}
  </script>
</body>
</html>
`;

writeFileSync(path.join(AQUI, "studybuddy.html"), saida);
console.log(
  "studybuddy.html gerado:",
  (saida.length / 1024).toFixed(1) + " KB",
  "·",
  paginas.length + " telas"
);
