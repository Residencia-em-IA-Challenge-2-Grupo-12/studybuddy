/* StudyBuddy — navegação SPA do protótipo.
   Intercepta links e formulários internos que apontam para .html, troca o
   conteúdo do <body> sem recarregar e mantém a URL e o histórico.
   Funciona servido por HTTP; em file:// a navegação normal continua. */

(function () {
  "use strict";

  var modoArquivo = window.location.protocol === "file:";
  var navegacaoAtual = 0;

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

  function limparAtributos(novoBody) {
    Array.prototype.slice.call(document.body.attributes).forEach(function (attr) {
      if (attr.name.indexOf("data-") === 0 && !novoBody.hasAttribute(attr.name)) {
        document.body.removeAttribute(attr.name);
      }
    });
    document.body.removeAttribute("hidden");
  }

  function trocarConteudo(doc) {
    var novoBody = doc.body;
    if (!novoBody) return false;

    /* Os scripts já estão carregados; não reinjetar. */
    Array.prototype.forEach.call(novoBody.querySelectorAll("script"), function (script) {
      script.remove();
    });

    limparAtributos(novoBody);

    document.body.className = novoBody.className;
    Array.prototype.forEach.call(novoBody.attributes, function (attr) {
      if (attr.name !== "class") {
        document.body.setAttribute(attr.name, attr.value);
      }
    });

    document.body.innerHTML = novoBody.innerHTML;
    document.title = doc.title;
    return true;
  }

  async function navegar(href, empilhar) {
    var token = ++navegacaoAtual;

    try {
      var resposta = await fetch(href, { credentials: "same-origin" });
      if (!resposta.ok) throw new Error("HTTP " + resposta.status);

      var texto = await resposta.text();
      var doc = new DOMParser().parseFromString(texto, "text/html");

      if (token !== navegacaoAtual) return;

      if (empilhar) {
        window.history.pushState({ href: href }, "", href);
      }

      if (!trocarConteudo(doc)) throw new Error("Página sem body");

      if (window.StudyBuddy && typeof window.StudyBuddy.iniciar === "function") {
        window.StudyBuddy.iniciar();
      }

      window.scrollTo(0, 0);

      var principal = document.getElementById("conteudo");
      if (principal) {
        principal.setAttribute("tabindex", "-1");
        principal.focus({ preventScroll: true });
      }

      anunciar(doc.title);
    } catch (erro) {
      if (token === navegacaoAtual) {
        window.location.href = href;
      }
    }
  }

  function urlDoLink(link) {
    var href = link.getAttribute("href");
    if (!href || href.charAt(0) === "#") return null;
    if (/^(mailto:|tel:|javascript:)/i.test(href)) return null;

    var url;
    try {
      url = new URL(href, window.location.href);
    } catch (erro) {
      return null;
    }

    if (url.origin !== window.location.origin) return null;
    if (!/\.html$/i.test(url.pathname)) return null;
    return url;
  }

  document.addEventListener("click", function (evento) {
    if (modoArquivo) return;
    if (evento.defaultPrevented || evento.button !== 0) return;
    if (evento.metaKey || evento.ctrlKey || evento.shiftKey || evento.altKey) return;

    var link = evento.target.closest ? evento.target.closest("a") : null;
    if (!link) return;
    if (link.target === "_blank" || link.hasAttribute("download")) return;

    var url = urlDoLink(link);
    if (!url) return;

    evento.preventDefault();
    navegar(url.href, true);
  });

  document.addEventListener("submit", function (evento) {
    if (modoArquivo) return;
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

    evento.preventDefault();
    navegar(url.href, true);
  });

  window.addEventListener("popstate", function () {
    if (modoArquivo) return;
    navegar(window.location.href, false);
  });

  if ("scrollRestoration" in window.history) {
    window.history.scrollRestoration = "manual";
  }
})();
