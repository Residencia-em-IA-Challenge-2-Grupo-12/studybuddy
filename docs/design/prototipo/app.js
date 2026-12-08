/* StudyBuddy — comportamento do protótipo do épico 9.
   Sem dependências. Os estados são endereçáveis por query string:
   ?passo=1|2|3, ?calendar=conectando|negado|conectado,
   ?estado=lista|processando|revisao|recusado|erro|normal|reprovado|reducao|confirmado|recusa|vazio,
   ?resultado=mantido|ajuste, ?erro=1. */

(function () {
  "use strict";

  var RAIZ = document.documentElement;

  function lerArmazenamento(chave) {
    try {
      return window.localStorage.getItem(chave);
    } catch (erro) {
      return null;
    }
  }

  function gravarArmazenamento(chave, valor) {
    try {
      window.localStorage.setItem(chave, valor);
    } catch (erro) {
      /* file:// pode bloquear; o protótipo segue sem persistir. */
    }
  }

  function parametro(nome) {
    return new URLSearchParams(window.location.search).get(nome);
  }

  /* ---------- tema ---------- */

  var temaParametro = parametro("tema");
  var temaSalvo = lerArmazenamento("studybuddy-tema");

  if (temaParametro === "claro" || temaParametro === "escuro") {
    RAIZ.dataset.tema = temaParametro;
    gravarArmazenamento("studybuddy-tema", temaParametro);
  } else if (temaSalvo === "claro" || temaSalvo === "escuro") {
    RAIZ.dataset.tema = temaSalvo;
  }

  function temaAtual() {
    if (RAIZ.dataset.tema === "claro" || RAIZ.dataset.tema === "escuro") {
      return RAIZ.dataset.tema;
    }
    return window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "escuro"
      : "claro";
  }

  var iconeSol =
    '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';
  var iconeLua =
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z"/></svg>';

  function definirIconeTema(botao) {
    var escuro = temaAtual() === "escuro";
    botao.innerHTML = escuro ? iconeSol : iconeLua;
    botao.setAttribute(
      "aria-label",
      escuro ? "Usar tema claro" : "Usar tema escuro"
    );
    botao.setAttribute("title", escuro ? "Usar tema claro" : "Usar tema escuro");
  }

  function ligarTema() {
    var botoes = document.querySelectorAll("[data-tema-botao]");
    if (!botoes.length) return;

    Array.prototype.forEach.call(botoes, function (botao) {
      definirIconeTema(botao);
      botao.addEventListener("click", function () {
        var novo = temaAtual() === "escuro" ? "claro" : "escuro";
        RAIZ.dataset.tema = novo;
        gravarArmazenamento("studybuddy-tema", novo);
        Array.prototype.forEach.call(botoes, definirIconeTema);
      });
    });
  }

  /* ---------- mostrar e ocultar senha ---------- */

  function ligarSenhas() {
    var botoes = document.querySelectorAll("[data-senha-botao]");
    Array.prototype.forEach.call(botoes, function (botao) {
      var entrada = botao.parentElement.querySelector("input");
      if (!entrada) return;

      var iconeAberto = botao.innerHTML;
      var iconeFechado =
        '<svg viewBox="0 0 24 24" aria-hidden="true">' +
        '<path d="m3 3 18 18"/>' +
        '<path d="M10.6 6.2A10.8 10.8 0 0 1 12 6c6.5 0 10 6 10 6a17 17 0 0 1-3.2 3.9"/>' +
        '<path d="M6.4 6.4C3.6 8.3 2 12 2 12s3.5 6 10 6a10.7 10.7 0 0 0 4.1-.8"/>' +
        '<path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>' +
        "</svg>";

      botao.addEventListener("click", function () {
        var mostrar = entrada.type === "password";
        entrada.type = mostrar ? "text" : "password";
        botao.setAttribute("aria-pressed", String(mostrar));
        botao.setAttribute("aria-label", mostrar ? "Ocultar senha" : "Mostrar senha");
        botao.innerHTML = mostrar ? iconeFechado : iconeAberto;
      });
    });
  }

  /* ---------- interruptores ---------- */

  function ligarInterruptores() {
    var interruptores = document.querySelectorAll(".interruptor");
    Array.prototype.forEach.call(interruptores, function (botao) {
      botao.addEventListener("click", function () {
        var ligado = botao.getAttribute("aria-checked") === "true";
        botao.setAttribute("aria-checked", ligado ? "false" : "true");
      });
    });
  }

  /* ---------- abas ---------- */

  function ligarAbas() {
    var grupos = document.querySelectorAll("[data-abas]");
    Array.prototype.forEach.call(grupos, function (grupo) {
      var abas = grupo.querySelectorAll("button");
      Array.prototype.forEach.call(abas, function (aba) {
        aba.addEventListener("click", function () {
          Array.prototype.forEach.call(abas, function (outra) {
            outra.setAttribute("aria-selected", "false");
          });
          aba.setAttribute("aria-selected", "true");
        });
      });
    });
  }

  /* ---------- ícones ---------- */

  var icones = {
    inicio:
      '<path d="M3 10.5 12 3l9 7.5"/><path d="M5.5 9.5V20h13V9.5"/>',
    plano:
      '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M8 3v4M16 3v4M3 10h18"/><path d="M8 14h3M8 17h6"/>',
    materiais:
      '<path d="M4 15V6a2 2 0 0 1 2-2h5l2 3h5a2 2 0 0 1 2 2v6"/><path d="M12 11v8M8.5 15.5 12 19l3.5-3.5"/>',
    compromissos:
      '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 7h6M9 11h6M9 15h4"/>',
    assistente:
      '<path d="M21 11.5a8.5 8.5 0 0 1-8.5 8.5H5l-2 2v-9a8.5 8.5 0 0 1 8.5-8.5h1A8.5 8.5 0 0 1 21 11.5Z"/><path d="M8 11h8M8 14.5h5"/>',
    ciclo:
      '<path d="M20 12a8 8 0 1 1-2.34-5.66"/><path d="M20 4v4h-4"/>',
    bemestar:
      '<path d="M12 20s-7-4.35-7-9a4 4 0 0 1 7-2.65A4 4 0 0 1 19 11c0 4.65-7 9-7 9Z"/>',
    conta:
      '<circle cx="12" cy="8" r="3.5"/><path d="M5 20a7 7 0 0 1 14 0"/>',
    busca:
      '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.2-3.2"/>',
    sino:
      '<path d="M18 8a6 6 0 1 0-12 0c0 6-2 7-2 7h16s-2-1-2-7"/><path d="M10.3 19a2 2 0 0 0 3.4 0"/>',
    seta:
      '<path d="M5 12h14M13 6l6 6-6 6"/>',
    esquerda:
      '<path d="M19 12H5M11 6l-6 6 6 6"/>',
    baixo:
      '<path d="m6 9 6 6 6-6"/>',
    mais:
      '<path d="M12 5v14M5 12h14"/>',
    check:
      '<path d="m5 12 4 4L19 6"/>',
    microfone:
      '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8"/>',
    impressora:
      '<path d="M7 8V4h10v4"/><rect x="4" y="8" width="16" height="8" rx="2"/><path d="M7 16h10v4H7z"/>',
    fechar:
      '<path d="m6 6 12 12M18 6 6 18"/>',
    atualizar:
      '<path d="M20 11a8 8 0 0 0-14.9-4L4 9"/><path d="M4 4v5h5"/><path d="M4 13a8 8 0 0 0 14.9 4L20 15"/><path d="M20 20v-5h-5"/>',
  };

  function svg(nome) {
    return (
      '<svg viewBox="0 0 24 24" aria-hidden="true">' +
      (icones[nome] || "") +
      "</svg>"
    );
  }

  /* ---------- navegação principal ---------- */

  var itensNav = [
    { id: "hoje", rotulo: "Hoje", href: "hoje.html", icone: "inicio" },
    { id: "plano", rotulo: "Planejamento", href: "plano.html", icone: "plano" },
    { id: "materiais", rotulo: "Materiais", href: "materiais.html", icone: "materiais" },
    { id: "compromissos", rotulo: "Compromissos", href: "compromissos.html", icone: "compromissos" },
    { id: "assistente", rotulo: "Assistente", href: "assistente.html", icone: "assistente" },
  ];

  function montarBarra() {
    var alvo = document.querySelector("[data-barra]");
    if (!alvo) return;

    var tela = document.body.dataset.tela || "";

    var links = itensNav
      .map(function (item) {
        var atual = item.id === tela ? ' aria-current="page"' : "";
        return (
          '<a href="' +
          item.href +
          '"' +
          atual +
          ">" +
          svg(item.icone) +
          '<span class="barra__rotulo-longo">' +
          item.rotulo +
          "</span>" +
          '<span class="barra__rotulo-curto">' +
          item.rotulo +
          "</span></a>"
        );
      })
      .join("");

    alvo.className = "barra";
    alvo.innerHTML =
      '<a class="marca" href="index.html">' +
      '<img class="marca__logo marca__logo--claro" src="marca/logo-horizontal-claro.png" alt="StudyBuddy" width="1848" height="460">' +
      '<img class="marca__logo marca__logo--escuro" src="marca/logo-horizontal-escuro.png" alt="StudyBuddy" width="1848" height="460">' +
      "</a>" +
      '<nav class="barra__nav" aria-label="Principal">' +
      links +
      "</nav>" +
      '<div class="barra__extra" aria-label="Ajustes">' +
      '<a href="bem-estar.html">' + svg("bemestar") + "Bem-estar</a>" +
      '<a href="conta.html">' + svg("conta") + "Conta</a>" +
      "</div>" +
      '<a class="barra__pe" href="conta.html">' +
      '<span class="avatar avatar--sm">BC</span>' +
      '<span class="barra__pe-texto">' +
      '<span class="barra__pe-nome">Bob Const</span>' +
      '<span class="barra__pe-email">bob@studybuddy.app</span>' +
      "</span>" +
      "</a>";
  }

  /* Mantém o item ativo visível na navegação horizontal do celular. */
  function centralizarNavAtiva() {
    var nav = document.querySelector(".barra__nav");
    var ativo = nav && nav.querySelector('[aria-current="page"]');
    if (!nav || !ativo) return;
    if (!window.matchMedia("(max-width: 1023px)").matches) return;
    nav.scrollLeft = ativo.offsetLeft - nav.offsetLeft - 8;
  }

  /* ---------- topo ---------- */

  /* O topo é compartilhado; cada tela recebe só as ações que fazem sentido nela. */
  function montarTopo() {
    var alvo = document.querySelector("[data-topo]");
    if (!alvo) return;

    var tela = document.body.dataset.tela || "";
    var titulo = document.body.dataset.titulo || "";
    var subtitulo = document.body.dataset.sub || "";

    var busca =
      '<form class="busca" role="search" onsubmit="return false">' +
      svg("busca") +
      '<label class="somente-leitor" for="busca-topo">Buscar</label>' +
      '<input id="busca-topo" type="search" placeholder="Buscar matérias, materiais ou prazos">' +
      "</form>" +
      '<button class="botao-icone busca-icone" type="button" aria-label="Buscar">' +
      svg("busca") +
      "</button>";

    var periodo =
      '<button class="chip-periodo" type="button">Esta semana ' +
      svg("baixo") +
      "</button>";

    var notificacoes =
      '<button class="botao-icone" type="button" aria-label="Notificações">' +
      svg("sino") +
      "</button>";

    var usuario =
      '<a class="usuario" href="conta.html"><span class="avatar">BC</span><span class="usuario-nome">Bob Const</span></a>';

    var tema =
      '<button class="botao-icone" type="button" data-tema-botao></button>';

    var acoes = "";
    if (tela === "hoje") {
      acoes = periodo + notificacoes + usuario;
    } else if (tela === "materiais") {
      acoes = busca;
    } else if (tela === "conta") {
      acoes = tema;
    }

    alvo.className = "topo";
    alvo.innerHTML =
      '<div class="topo__titulo">' +
      "<h1>" +
      titulo +
      "</h1>" +
      (subtitulo ? '<p class="topo__sub">' + subtitulo + "</p>" : "") +
      "</div>" +
      (acoes ? '<div class="topo__acoes">' + acoes + "</div>" : "");
  }

  function montarShellMinimo() {
    var alvo = document.querySelector("[data-topo-minimo]");
    if (!alvo) return;

    alvo.className = "shell-minimo__topo";
    alvo.innerHTML =
      '<a class="marca" href="index.html">' +
      '<img class="marca__logo marca__logo--claro" src="marca/logo-horizontal-claro.png" alt="StudyBuddy" width="1848" height="460">' +
      '<img class="marca__logo marca__logo--escuro" src="marca/logo-horizontal-escuro.png" alt="StudyBuddy" width="1848" height="460">' +
      "</a>" +
      '<div class="shell-minimo__acoes">' +
      '<a class="botao botao--fantasma botao--pequeno" href="index.html">Mapa da jornada</a>' +
      '<button class="botao-icone" type="button" data-tema-botao></button>' +
      "</div>";
  }

  /* ---------- estados por query string ---------- */

  function aplicarEstados() {
    var grupos = document.querySelectorAll("[data-estado-grupo]");
    Array.prototype.forEach.call(grupos, function (grupo) {
      var nome =
        parametro(grupo.getAttribute("data-estado-grupo")) ||
        grupo.getAttribute("data-estado-padrao") ||
        "";
      var filhos = grupo.querySelectorAll("[data-estado]");
      var encontrou = false;

      Array.prototype.forEach.call(filhos, function (filho) {
        var ativo = filho.getAttribute("data-estado") === nome;
        filho.hidden = !ativo;
        if (ativo) encontrou = true;
      });

      if (!encontrou && filhos.length) {
        filhos[0].hidden = false;
      }
    });

    if (parametro("erro") === "1") {
      var aviso = document.querySelector("[data-erro-login]");
      if (aviso) aviso.hidden = false;
      var senha = document.getElementById("senha");
      if (senha) {
        senha.setAttribute("aria-invalid", "true");
        senha.setAttribute("aria-describedby", "erro-senha");
      }
    }

    var resultado = parametro("resultado");
    if (resultado === "mantido" || resultado === "ajuste") {
      mostrarResultadoCheckin(resultado);
    }

    var avisoPlano = document.querySelector("[data-aviso-plano]");
    if (avisoPlano) {
      avisoPlano.hidden = parametro("plano") !== "confirmado";
    }

    var ajustadoCheckin = parametro("checkin") === "ajustado";
    var avisoCheckin = document.querySelector("[data-aviso-checkin]");
    if (avisoCheckin) avisoCheckin.hidden = !ajustadoCheckin;
    Array.prototype.forEach.call(
      document.querySelectorAll("[data-sessao-original]"),
      function (el) {
        el.hidden = ajustadoCheckin;
      }
    );
    Array.prototype.forEach.call(
      document.querySelectorAll("[data-sessao-ajustada]"),
      function (el) {
        el.hidden = !ajustadoCheckin;
      }
    );
  }

  /* ---------- onboarding em três passos ---------- */

  var rotulosPasso = ["Cronotipo", "Sono e refeições", "Google Calendar"];

  function aplicarPassoOnboarding() {
    var passos = document.querySelectorAll("[data-passo]");
    if (!passos.length) return;

    var total = passos.length;
    var passo = parseInt(parametro("passo") || "1", 10);
    if (isNaN(passo) || passo < 1 || passo > total) passo = 1;

    Array.prototype.forEach.call(passos, function (el) {
      el.hidden = parseInt(el.getAttribute("data-passo"), 10) !== passo;
    });

    var barras = document.querySelectorAll(".onb__progresso span");
    Array.prototype.forEach.call(barras, function (barra, indice) {
      barra.setAttribute("data-ativo", indice < passo ? "true" : "false");
    });

    var chip = document.querySelector("[data-passo-rotulo]");
    if (chip) {
      chip.textContent =
        "Passo " + passo + " de " + total + " · " + rotulosPasso[passo - 1];
    }

    var progresso = document.querySelector(".onb__progresso");
    if (progresso) {
      progresso.setAttribute("aria-valuenow", String(passo));
      progresso.setAttribute("aria-label", "Passo " + passo + " de " + total);
    }

    var voltar = document.querySelector("[data-voltar]");
    var avancar = document.querySelector("[data-avancar]");
    if (voltar) {
      voltar.href = passo === 1 ? "cadastro.html" : "?passo=" + (passo - 1);
    }
    if (avancar) {
      avancar.href = passo === total ? "hoje.html" : "?passo=" + (passo + 1);
      avancar.textContent = passo === total ? "Concluir" : "Continuar";
    }

    var calendario = document.querySelector("[data-calendario-grupo]");
    if (calendario) {
      var estado = parametro("calendar") || "inicial";
      var blocos = calendario.querySelectorAll("[data-calendario-estado]");
      var achou = false;
      Array.prototype.forEach.call(blocos, function (bloco) {
        var ativo = bloco.getAttribute("data-calendario-estado") === estado;
        bloco.hidden = !ativo;
        if (ativo) achou = true;
      });
      if (!achou && blocos.length) blocos[0].hidden = false;
    }
  }

  /* ---------- check-in ---------- */

  function ligarEscalas() {
    var grupos = document.querySelectorAll("[data-escala]");
    Array.prototype.forEach.call(grupos, function (grupo) {
      var botoes = grupo.querySelectorAll("button[data-valor]");
      var temPadrao = grupo.querySelector('button[aria-pressed="true"]');
      Array.prototype.forEach.call(botoes, function (botao) {
        if (!temPadrao) botao.setAttribute("aria-pressed", "false");
        botao.addEventListener("click", function () {
          Array.prototype.forEach.call(botoes, function (outro) {
            outro.setAttribute("aria-pressed", "false");
          });
          botao.setAttribute("aria-pressed", "true");
        });
      });
    });
  }

  function ligarVoz() {
    var botoes = document.querySelectorAll("[data-voz]");
    if (!botoes.length) return;

    Array.prototype.forEach.call(botoes, function (botao) {
      var caixa = document.querySelector("[data-transcricao]");
      var rotulo = botao.querySelector("[data-voz-rotulo]");
      var alvoId = botao.getAttribute("data-voz-alvo");

      function encerrar() {
        botao.setAttribute("data-gravando", "false");
        botao.setAttribute("aria-pressed", "false");
        if (rotulo) rotulo.textContent = "Falar em vez de digitar";
        else botao.setAttribute("aria-label", "Falar");
      }

      botao.addEventListener("click", function () {
        var gravando = botao.getAttribute("data-gravando") === "true";
        if (!gravando) {
          botao.setAttribute("data-gravando", "true");
          botao.setAttribute("aria-pressed", "true");
          if (rotulo) rotulo.textContent = "Gravando… toque para parar";
          else botao.setAttribute("aria-label", "Gravando… toque para parar");
          if (caixa) caixa.hidden = false;
          setTimeout(function () {
            if (botao.getAttribute("data-gravando") !== "true") return;
            encerrar();
            var campo = alvoId
              ? document.getElementById(alvoId)
              : caixa
              ? caixa.querySelector("textarea")
              : null;
            if (campo) {
              campo.value = alvoId
                ? "Como revisar integrais para a prova de sexta?"
                : "Energia 3 de 5, estresse 2 de 5, dormi umas 7 horas. Consigo estudar à noite.";
            }
          }, 1600);
        } else {
          encerrar();
        }
      });
    });
  }

  function valorEscala(nome) {
    var grupo = document.querySelector('[data-escala="' + nome + '"]');
    if (!grupo) return null;
    var ativo = grupo.querySelector('button[aria-pressed="true"]');
    return ativo ? parseInt(ativo.getAttribute("data-valor"), 10) : null;
  }

  function mostrarResultadoCheckin(tipo) {
    var resultado = document.querySelector("[data-resultado-checkin]");
    if (!resultado) return;

    var form = document.querySelector("[data-checkin]");
    if (form) form.hidden = true;
    resultado.hidden = false;

    var blocos = resultado.querySelectorAll("[data-resultado-estado]");
    Array.prototype.forEach.call(blocos, function (bloco) {
      bloco.hidden = bloco.getAttribute("data-resultado-estado") !== tipo;
    });

    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function ligarCheckin() {
    var form = document.querySelector("[data-checkin]");
    if (!form) return;

    var voz = document.querySelector("[data-transcricao] textarea");
    form.addEventListener("submit", function (evento) {
      evento.preventDefault();

      var energia = valorEscala("energia");
      var estresse = valorEscala("estresse");

      if (voz && voz.value.trim()) {
        mostrarResultadoCheckin("ajuste");
        return;
      }

      if (energia === null || estresse === null) {
        var primeira = form.querySelector("[data-escala] button");
        if (primeira) primeira.focus();
        return;
      }

      var tipo = energia <= 2 || estresse >= 4 || energia - estresse <= -2
        ? "ajuste"
        : "mantido";
      mostrarResultadoCheckin(tipo);
    });
  }

  /* ---------- diálogos, impressão e blocos do plano ---------- */

  function ligarDialogos() {
    var aberturas = document.querySelectorAll("[data-abrir-dialogo]");
    Array.prototype.forEach.call(aberturas, function (botao) {
      botao.addEventListener("click", function () {
        var dialogo = document.getElementById(
          botao.getAttribute("data-abrir-dialogo")
        );
        if (dialogo && typeof dialogo.showModal === "function") {
          var atual = botao.closest("dialog");
          if (atual) atual.close();
          dialogo.showModal();
        }
      });
    });

    var fechamentos = document.querySelectorAll("[data-fechar-dialogo]");
    Array.prototype.forEach.call(fechamentos, function (botao) {
      botao.addEventListener("click", function () {
        var dialogo = botao.closest("dialog");
        if (dialogo) dialogo.close();
      });
    });

    var dialogos = document.querySelectorAll("dialog");
    Array.prototype.forEach.call(dialogos, function (dialogo) {
      dialogo.addEventListener("click", function (evento) {
        if (evento.target === dialogo) dialogo.close();
      });
    });

    var confirmacao = document.querySelector("[data-confirmar-exclusao]");
    var excluir = document.querySelector("[data-excluir]");
    if (confirmacao && excluir) {
      confirmacao.addEventListener("input", function () {
        excluir.disabled =
          confirmacao.value.trim().toUpperCase() !== "EXCLUIR";
      });
    }

    var blocos = document.querySelectorAll("[data-bloco]");
    Array.prototype.forEach.call(blocos, function (bloco) {
      bloco.addEventListener("click", function () {
        var dialogo = document.getElementById("justificativa");
        if (!dialogo) return;
        var dados = {
          titulo: bloco.getAttribute("data-titulo") || "",
          hora: bloco.getAttribute("data-hora") || "",
          motivo: bloco.getAttribute("data-motivo") || "",
          fonte: bloco.getAttribute("data-fonte") || "",
        };
        Object.keys(dados).forEach(function (chave) {
          var alvo = dialogo.querySelector('[data-campo="' + chave + '"]');
          if (alvo) alvo.textContent = dados[chave];
        });
        if (typeof dialogo.showModal === "function") dialogo.showModal();
      });
    });
  }


  function ligarImpressao() {
    var botoes = document.querySelectorAll("[data-imprimir]");
    Array.prototype.forEach.call(botoes, function (botao) {
      botao.addEventListener("click", function () {
        window.print();
      });
    });
  }

  /* ---------- assistente ---------- */

  function ligarAssistente() {
    var form = document.querySelector("[data-chat]");
    if (!form) return;

    var lista = document.querySelector("[data-chat-mensagens]");
    var entrada = form.querySelector("#pergunta");
    var arquivoInput = form.querySelector("[data-chat-arquivo]");
    var anexo = form.querySelector("[data-chat-anexo]");
    var anexoNome = form.querySelector("[data-chat-anexo-nome]");
    var anexoRemover = form.querySelector("[data-chat-anexo-remover]");
    var anexar = form.querySelector("[data-chat-anexar]");
    var arquivoSelecionado = null;

    function mostrarConversa() {
      var grupo = document.querySelector("[data-estado-grupo]");
      if (!grupo) return;
      Array.prototype.forEach.call(
        grupo.querySelectorAll("[data-estado]"),
        function (bloco) {
          bloco.hidden = bloco.getAttribute("data-estado") !== "normal";
        }
      );
    }

    function limparAnexo() {
      arquivoSelecionado = null;
      if (arquivoInput) arquivoInput.value = "";
      if (anexo) anexo.hidden = true;
      if (anexoNome) anexoNome.textContent = "";
    }

    if (anexar && arquivoInput) {
      anexar.addEventListener("click", function () {
        arquivoInput.click();
      });
    }

    if (arquivoInput) {
      arquivoInput.addEventListener("change", function () {
        var arquivo = arquivoInput.files && arquivoInput.files[0];
        arquivoSelecionado = arquivo || null;
        if (arquivo) {
          if (anexoNome) anexoNome.textContent = arquivo.name;
          if (anexo) anexo.hidden = false;
          if (entrada) entrada.focus();
        } else if (anexo) {
          anexo.hidden = true;
        }
      });
    }

    if (anexoRemover) {
      anexoRemover.addEventListener("click", function () {
        limparAnexo();
        if (entrada) entrada.focus();
      });
    }

    if (parametro("alterar") === "1" && entrada) {
      entrada.focus();
    }

    form.addEventListener("submit", function (evento) {
      evento.preventDefault();
      if (!lista || !entrada) return;

      var texto = entrada.value.trim();
      if (!texto && !arquivoSelecionado) return;

      var pedePlano =
        !!arquivoSelecionado && /plan|cronograma/i.test(texto);

      mostrarConversa();

      var pergunta = document.createElement("div");
      pergunta.className = "chat__pergunta";

      if (texto) {
        var textoNo = document.createElement("span");
        textoNo.textContent = texto;
        pergunta.appendChild(textoNo);
      }

      if (arquivoSelecionado) {
        var arquivoNo = document.createElement("span");
        arquivoNo.className = "chat__pergunta-anexo";
        arquivoNo.textContent = arquivoSelecionado.name;
        pergunta.appendChild(arquivoNo);
      }

      lista.appendChild(pergunta);

      if (pedePlano) {
        var revisao = document.createElement("div");
        revisao.className = "chat__resposta";
        revisao.innerHTML =
          "<p><strong>Li a ementa de Cálculo II.</strong> Encontrei a prova 2 em 4 dias, 12 tópicos e 60h de carga; as questões 9 a 12 cobrem integrais por partes e substituição.</p>" +
          "<p>Montei um plano de 12 sessões para a semana, com revisão espaçada e o sono das 00h às 08h protegido.</p>" +
          '<div class="plano-revisao-acoes"><a class="botao botao--primario" href="plano.html?revisao=1">Revisar planejamento</a></div>';
        lista.appendChild(revisao);
      } else {
        var resposta = document.createElement("div");
        resposta.className = "chat__resposta";
        resposta.innerHTML =
          "<p>Consigo montar uma revisão curta com base no seu plano e nas fontes do seu material. " +
          "Comece pelas questões 9 a 12 da Lista 3, que cobrem integrais trigonométricas, e reserve 45 minutos " +
          "antes da prova para refazer as que errar.</p>" +
          '<p class="texto-micro secundario">Resposta de demonstração do protótipo.</p>';
        lista.appendChild(resposta);
      }

      entrada.value = "";
      limparAnexo();
      lista.scrollIntoView({ block: "end", behavior: "smooth" });
    });
  }

  /* ---------- menu de ações do chat ---------- */

  function ligarMenuAdicionar() {
    var caixa = document.querySelector("[data-menu-add]");
    if (!caixa) return;

    var botao = caixa.querySelector("[data-menu-add-botao]");
    var lista = caixa.querySelector("[data-menu-add-lista]");
    if (!botao || !lista) return;

    function fechar() {
      lista.hidden = true;
      botao.setAttribute("aria-expanded", "false");
    }

    botao.addEventListener("click", function (evento) {
      evento.stopPropagation();
      var aberto = !lista.hidden;
      lista.hidden = aberto;
      botao.setAttribute("aria-expanded", aberto ? "false" : "true");
    });

    Array.prototype.forEach.call(lista.querySelectorAll("button"), function (item) {
      item.addEventListener("click", fechar);
    });

    if (window.__sbMenuFechar) {
      document.removeEventListener("click", window.__sbMenuFechar);
      document.removeEventListener("keydown", window.__sbMenuTeclado);
    }
    window.__sbMenuFechar = function (evento) {
      if (!caixa.contains(evento.target)) fechar();
    };
    window.__sbMenuTeclado = function (evento) {
      if (evento.key === "Escape") fechar();
    };
    document.addEventListener("click", window.__sbMenuFechar);
    document.addEventListener("keydown", window.__sbMenuTeclado);
  }

  /* ---------- pomodoro ---------- */

  function ligarPomodoro() {
    if (window.__sbPomodoroIntervalo) {
      clearInterval(window.__sbPomodoroIntervalo);
      window.__sbPomodoroIntervalo = null;
    }
    if (window.__sbPomodoroAlerta) {
      clearInterval(window.__sbPomodoroAlerta);
      window.__sbPomodoroAlerta = null;
    }

    var raiz = document.querySelector("[data-pomodoro]");
    if (!raiz) return;

    var tempo = raiz.querySelector("[data-pomodoro-tempo]");
    var modo = raiz.querySelector("[data-pomodoro-modo]");
    var botao = raiz.querySelector("[data-pomodoro-botao]");
    var focoInput = raiz.querySelector("[data-pomodoro-foco]");
    var pausaInput = raiz.querySelector("[data-pomodoro-pausa]");
    var anel = raiz.querySelector("[data-pomodoro-anel]");
    var pular = raiz.querySelector("[data-pomodoro-pular]");
    var zerar = raiz.querySelector("[data-pomodoro-zerar]");
    if (!tempo || !modo || !botao || !focoInput || !pausaInput) return;

    var duracoes = {
      foco: (parseInt(focoInput.value, 10) || 25) * 60,
      pausa: (parseInt(pausaInput.value, 10) || 5) * 60,
    };
    var atual = "foco";
    var restante = duracoes[atual];
    var rodando = false;
    var circunferencia = 2 * Math.PI * 52;
    var audioCtx = null;

    if (anel) {
      anel.style.strokeDasharray = circunferencia;
      anel.style.strokeDashoffset = circunferencia;
    }

    function garantirAudio() {
      var AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return null;
      if (!audioCtx) audioCtx = new AudioCtx();
      if (audioCtx.state === "suspended") audioCtx.resume();
      return audioCtx;
    }

    function tocarBipe() {
      var ctx = garantirAudio();
      if (!ctx) return;
      var agora = ctx.currentTime;
      [0, 0.18].forEach(function (atraso, indice) {
        var osc = ctx.createOscillator();
        var ganho = ctx.createGain();
        osc.type = "sine";
        osc.frequency.value = indice === 0 ? 880 : 1174.66;
        ganho.gain.setValueAtTime(0.0001, agora + atraso);
        ganho.gain.exponentialRampToValueAtTime(0.2, agora + atraso + 0.02);
        ganho.gain.exponentialRampToValueAtTime(0.0001, agora + atraso + 0.35);
        osc.connect(ganho);
        ganho.connect(ctx.destination);
        osc.start(agora + atraso);
        osc.stop(agora + atraso + 0.4);
      });
    }

    function pararAlerta() {
      if (window.__sbPomodoroAlerta) {
        clearInterval(window.__sbPomodoroAlerta);
        window.__sbPomodoroAlerta = null;
      }
    }

    function tocarAlerta() {
      pararAlerta();
      tocarBipe();
      window.__sbPomodoroAlerta = setInterval(tocarBipe, 1600);
    }

    function formatar(segundos) {
      var minutos = Math.floor(segundos / 60);
      var seg = segundos % 60;
      return (
        (minutos < 10 ? "0" : "") + minutos + ":" + (seg < 10 ? "0" : "") + seg
      );
    }

    function pintar() {
      tempo.textContent = formatar(restante);
      modo.textContent = atual === "foco" ? "Foco" : "Pausa";
      botao.textContent = rodando
        ? "Pausar"
        : atual === "foco"
        ? "Iniciar foco"
        : "Iniciar pausa";
      if (anel) {
        var total = duracoes[atual];
        var progresso = total > 0 ? 1 - restante / total : 0;
        anel.style.strokeDashoffset = circunferencia * (1 - progresso);
      }
    }

    function parar() {
      rodando = false;
      if (window.__sbPomodoroIntervalo) {
        clearInterval(window.__sbPomodoroIntervalo);
        window.__sbPomodoroIntervalo = null;
      }
      pintar();
    }

    function iniciarContagem() {
      garantirAudio();
      rodando = true;
      window.__sbPomodoroIntervalo = setInterval(function () {
        restante -= 1;
        if (restante <= 0) {
          parar();
          atual = atual === "foco" ? "pausa" : "foco";
          restante = duracoes[atual];
          pintar();
          tocarAlerta();
        } else {
          pintar();
        }
      }, 1000);
      pintar();
    }

    function atualizarDuracao() {
      var foco = parseInt(focoInput.value, 10);
      var pausa = parseInt(pausaInput.value, 10);
      var mudouAtual = false;
      if (Number.isFinite(foco) && foco >= 1 && foco <= 120) {
        duracoes.foco = foco * 60;
        if (atual === "foco") mudouAtual = true;
      }
      if (Number.isFinite(pausa) && pausa >= 1 && pausa <= 60) {
        duracoes.pausa = pausa * 60;
        if (atual === "pausa") mudouAtual = true;
      }
      if (mudouAtual && !rodando) restante = duracoes[atual];
      pintar();
    }

    function fixarDuracao() {
      focoInput.value = Math.round(duracoes.foco / 60);
      pausaInput.value = Math.round(duracoes.pausa / 60);
    }

    focoInput.addEventListener("input", atualizarDuracao);
    pausaInput.addEventListener("input", atualizarDuracao);
    focoInput.addEventListener("change", fixarDuracao);
    pausaInput.addEventListener("change", fixarDuracao);

    if (pular) {
      pular.addEventListener("click", function () {
        pararAlerta();
        atual = atual === "foco" ? "pausa" : "foco";
        restante = duracoes[atual];
        pintar();
      });
    }

    if (zerar) {
      zerar.addEventListener("click", function () {
        pararAlerta();
        parar();
        atual = "foco";
        restante = duracoes.foco;
        pintar();
      });
    }

    botao.addEventListener("click", function () {
      if (rodando) {
        parar();
      } else {
        pararAlerta();
        iniciarContagem();
      }
    });

    pintar();
  }

  /* ---------- gráfico de bem-estar ---------- */

  function ligarGraficoBem() {
    var graficos = document.querySelectorAll("[data-grafico-bem]");
    Array.prototype.forEach.call(graficos, function (grafico) {
      var svg = grafico.querySelector("svg");
      var tooltip = grafico.querySelector("[data-grafico-tooltip]");
      var linha = grafico.querySelector("[data-grafico-linha]");
      var hits = grafico.querySelectorAll("[data-grafico-dia]");
      if (!svg || !tooltip || !linha || !hits.length) return;

      var largura = svg.viewBox.baseVal.width || 560;

      function centroDo(hit) {
        return (
          parseFloat(hit.getAttribute("x")) +
          parseFloat(hit.getAttribute("width")) / 2
        );
      }

      function esconder() {
        tooltip.hidden = true;
        linha.setAttribute("hidden", "hidden");
      }

      function mostrar(evento) {
        var caixa = svg.getBoundingClientRect();
        if (!caixa.width) return;

        var x = ((evento.clientX - caixa.left) / caixa.width) * largura;
        var alvo = hits[0];
        var distancia = Math.abs(centroDo(alvo) - x);

        Array.prototype.forEach.call(hits, function (hit) {
          var d = Math.abs(centroDo(hit) - x);
          if (d < distancia) {
            alvo = hit;
            distancia = d;
          }
        });

        var centro = centroDo(alvo);
        linha.setAttribute("x1", centro);
        linha.setAttribute("x2", centro);
        linha.removeAttribute("hidden");

        tooltip.innerHTML =
          "<strong>" + alvo.getAttribute("data-grafico-dia") + "</strong>" +
          "<span>Energia " + alvo.getAttribute("data-grafico-energia") + "/5</span>" +
          "<span>Estresse " + alvo.getAttribute("data-grafico-estresse") + "/5</span>";

        var pct = (centro / largura) * 100;
        pct = Math.max(14, Math.min(86, pct));
        tooltip.style.left = pct + "%";
        tooltip.hidden = false;
      }

      svg.addEventListener("pointermove", mostrar);
      svg.addEventListener("pointerdown", mostrar);
      svg.addEventListener("pointerleave", esconder);
    });
  }

  /* ---------- início ---------- */

  function aplicarRevisao() {
    if (parametro("revisao") !== "1") {
      document.body.removeAttribute("data-revisao");
      return;
    }
    document.body.setAttribute("data-revisao", "true");
    document.body.dataset.titulo = "Revisar plano gerado";
    document.body.dataset.sub =
      "Confira a semana antes de confirmar, pedir alterações ou cancelar.";
    document.title = "Revisar plano — StudyBuddy";
  }

  function iniciar() {
    montarBarra();
    centralizarNavAtiva();
    aplicarRevisao();
    montarTopo();
    montarShellMinimo();
    ligarTema();
    ligarSenhas();
    ligarInterruptores();
    ligarAbas();
    ligarEscalas();
    ligarVoz();
    ligarCheckin();
    ligarDialogos();
    ligarMenuAdicionar();
    ligarPomodoro();
    ligarGraficoBem();
    ligarImpressao();
    ligarAssistente();
    aplicarPassoOnboarding();
    aplicarEstados();
  }

  /* O router chama iniciar() depois de trocar o conteúdo da página. */
  window.StudyBuddy = { iniciar: iniciar };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", iniciar);
  } else {
    iniciar();
  }
})();
