/* Exporta as telas do redesenho em PNG usando o Chromium do Playwright via CDP.
   Uso: node capturar.mjs [filtro]
   Ex.: node capturar.mjs hoje
   O filtro é opcional e casa com o nome do arquivo de saída. */

import { spawn } from "node:child_process";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const AQUI = path.dirname(fileURLToPath(import.meta.url));
const SAIDA = path.join(AQUI, "capturas");
const PORTA = 9334;
const CHROME =
  process.env.CHROME ||
  path.join(
    process.env.HOME,
    "Library/Caches/ms-playwright/chromium-1194/chrome-mac/Chromium.app/Contents/MacOS/Chromium"
  );

const filtro = process.argv[2] || "";

const telas = [
  { nome: "00-fundamentos", pagina: "00-fundamentos.html" },
  { nome: "index", pagina: "index.html" },
  { nome: "login", pagina: "login.html" },
  { nome: "login-erro", pagina: "login.html?erro=1", mobile: false },
  { nome: "cadastro", pagina: "cadastro.html" },
  { nome: "onboarding", pagina: "onboarding.html" },
  { nome: "onboarding-passo-2", pagina: "onboarding.html?passo=2", mobile: false },
  { nome: "onboarding-passo-3", pagina: "onboarding.html?passo=3", mobile: false },
  { nome: "onboarding-conectando", pagina: "onboarding.html?passo=3&calendar=conectando", mobile: false },
  { nome: "onboarding-conectado", pagina: "onboarding.html?passo=3&calendar=conectado", mobile: false },
  { nome: "onboarding-negado", pagina: "onboarding.html?passo=3&calendar=negado", mobile: false },
  { nome: "hoje", pagina: "hoje.html" },
  { nome: "check-in", pagina: "check-in.html" },
  { nome: "check-in-mantido", pagina: "check-in.html?resultado=mantido", mobile: false },
  { nome: "check-in-resultado", pagina: "check-in.html?resultado=ajuste", mobile: false },
  { nome: "materiais", pagina: "materiais.html" },
  { nome: "materiais-manual", pagina: "materiais.html", mobile: false, acao: "document.querySelector('[data-abrir-dialogo=\"material-manual\"]').click()" },
  { nome: "materiais-processando", pagina: "materiais.html?estado=processando", mobile: false },
  { nome: "materiais-revisao", pagina: "materiais.html?estado=revisao", mobile: false },
  { nome: "materiais-recusado", pagina: "materiais.html?estado=recusado", mobile: false },
  { nome: "materiais-erro", pagina: "materiais.html?estado=erro", mobile: false },
  { nome: "compromissos", pagina: "compromissos.html" },
  { nome: "compromissos-vazio", pagina: "compromissos.html?estado=vazio", mobile: false },
  { nome: "plano", pagina: "plano.html" },
  { nome: "plano-justificativa", pagina: "plano.html", mobile: false, acao: "document.querySelector('[data-bloco]').click()" },
  { nome: "plano-reprovado", pagina: "plano.html?estado=reprovado", mobile: false },
  { nome: "plano-reducao", pagina: "plano.html?estado=reducao", mobile: false },
  { nome: "plano-confirmado", pagina: "plano.html?estado=confirmado", mobile: false },
  { nome: "assistente", pagina: "assistente.html" },
  { nome: "assistente-vazio", pagina: "assistente.html?estado=vazio", mobile: false },
  { nome: "assistente-recusa", pagina: "assistente.html?estado=recusa", mobile: false },
  { nome: "assistente-erro", pagina: "assistente.html?estado=erro", mobile: false },
  { nome: "conta", pagina: "conta.html" },
  { nome: "gerenciar-conta", pagina: "gerenciar-conta.html" },
  { nome: "gerenciar-conta-exclusao", pagina: "gerenciar-conta.html", mobile: false, acao: "document.querySelector('[data-abrir-dialogo=\"excluir-conta\"]').click()" },
  { nome: "editar-perfil", pagina: "editar-perfil.html" },
  { nome: "ciclo", pagina: "ciclo.html" },
  { nome: "bem-estar", pagina: "bem-estar.html" },
  { nome: "bem-estar-limites", pagina: "bem-estar.html", mobile: false, acao: "document.querySelector('[data-abrir-dialogo=\"ajustar-limites\"]').click()" },
];

const capturas = [];

for (const item of telas) {
  capturas.push({ nome: item.nome + "-claro", pagina: item.pagina, tema: "claro", tela: "desktop", acao: item.acao });
  capturas.push({ nome: item.nome + "-escuro", pagina: item.pagina, tema: "escuro", tela: "desktop", acao: item.acao });
  if (item.mobile !== false) {
    capturas.push({ nome: item.nome + "-claro", pagina: item.pagina, tema: "claro", tela: "mobile", acao: item.acao });
  }
}

const alvos = capturas.filter((item) => item.nome.includes(filtro));

if (alvos.length === 0) {
  console.error("Nenhuma captura casa com o filtro:", filtro);
  process.exit(1);
}

const perfil = path.join("/tmp", "sb-redesenho-" + process.pid);
const chrome = spawn(
  CHROME,
  [
    "--headless=new",
    "--disable-gpu",
    "--hide-scrollbars",
    "--no-first-run",
    "--no-default-browser-check",
    "--allow-file-access-from-files",
    "--remote-debugging-port=" + PORTA,
    "--user-data-dir=" + perfil,
    "about:blank",
  ],
  { stdio: "ignore" }
);

function dormir(ms) {
  return new Promise((resolver) => setTimeout(resolver, ms));
}

async function esperarDevTools() {
  for (let i = 0; i < 120; i += 1) {
    try {
      const resposta = await fetch("http://127.0.0.1:" + PORTA + "/json/version");
      if (resposta.ok) return resposta.json();
    } catch (erro) {
      /* ainda subindo */
    }
    await dormir(100);
  }
  throw new Error("Chromium não abriu a porta de depuração");
}

const versao = await esperarDevTools();
const socket = new WebSocket(versao.webSocketDebuggerUrl);

await new Promise((resolver, rejeitar) => {
  socket.addEventListener("open", resolver, { once: true });
  socket.addEventListener("error", rejeitar, { once: true });
});

let sequencia = 0;
const pendentes = new Map();

socket.addEventListener("message", (evento) => {
  const mensagem = JSON.parse(evento.data);
  if (!mensagem.id) return;
  const pendente = pendentes.get(mensagem.id);
  if (!pendente) return;
  pendentes.delete(mensagem.id);
  if (mensagem.error) pendente.rejeitar(new Error(JSON.stringify(mensagem.error)));
  else pendente.resolver(mensagem.result);
});

function comando(method, params = {}, sessionId) {
  const id = ++sequencia;
  return new Promise((resolver, rejeitar) => {
    pendentes.set(id, { resolver, rejeitar });
    const corpo = { id, method, params };
    if (sessionId) corpo.sessionId = sessionId;
    socket.send(JSON.stringify(corpo));
  });
}

const { targetId } = await comando("Target.createTarget", { url: "about:blank" });
const { sessionId } = await comando("Target.attachToTarget", {
  targetId,
  flatten: true,
});

await comando("Page.enable", {}, sessionId);
await comando("Runtime.enable", {}, sessionId);

const medidas = {
  desktop: { width: 1440, height: 900, mobile: false, dpr: 1 },
  mobile: { width: 390, height: 844, mobile: true, dpr: 2 },
};

async function avaliar(expressao, awaitPromise = false) {
  const resultado = await comando(
    "Runtime.evaluate",
    { expression: expressao, awaitPromise, returnByValue: true },
    sessionId
  );
  return resultado.result ? resultado.result.value : undefined;
}

async function esperarPagina() {
  for (let i = 0; i < 120; i += 1) {
    const pronta = await avaliar(
      "(async () => { if (document.readyState !== 'complete') return false; try { await document.fonts.ready; } catch (e) {} return true; })()",
      true
    );
    if (pronta) return;
    await dormir(100);
  }
  throw new Error("A página não terminou de carregar");
}

await mkdir(SAIDA, { recursive: true });

for (const item of alvos) {
  const tela = medidas[item.tela];
  await comando(
    "Emulation.setDeviceMetricsOverride",
    {
      width: tela.width,
      height: tela.height,
      deviceScaleFactor: tela.dpr,
      mobile: tela.mobile,
      screenWidth: tela.width,
      screenHeight: tela.height,
    },
    sessionId
  );

  const [arquivo, consulta] = item.pagina.split("?");
  const url =
    pathToFileURL(path.join(AQUI, arquivo)).href +
    "?" +
    (consulta ? consulta + "&" : "") +
    "tema=" +
    item.tema;
  await comando("Page.navigate", { url }, sessionId);
  await esperarPagina();
  await dormir(300);

  if (item.acao) {
    await avaliar(item.acao);
    await dormir(400);
  }

  const dimensoes = await avaliar(
    "JSON.stringify({ conteudo: document.documentElement.scrollWidth, janela: document.documentElement.clientWidth })"
  );
  const medida = JSON.parse(dimensoes);
  if (medida.conteudo > medida.janela + 1) {
    console.warn("OVERFLOW", item.nome, item.tela, dimensoes);
  }

  const metricas = await comando("Page.getLayoutMetrics", {}, sessionId);
  const tamanho = metricas.cssContentSize;
  const largura = Math.min(tamanho.width, tela.width);
  let altura = Math.min(Math.ceil(tamanho.height), 8000);

  /* Estados com diálogo aberto são capturados só na viewport,
     para o backdrop não terminar no meio da página. */
  if (item.acao && !tela.mobile) altura = tela.height;

  if (tela.mobile) {
    for (let tentativa = 0; tentativa < 2; tentativa += 1) {
      await comando(
        "Emulation.setDeviceMetricsOverride",
        {
          width: tela.width,
          height: altura,
          deviceScaleFactor: tela.dpr,
          mobile: true,
          screenWidth: tela.width,
          screenHeight: altura,
        },
        sessionId
      );
      await dormir(180);
      const atual = await comando("Page.getLayoutMetrics", {}, sessionId);
      const nova = Math.min(Math.ceil(atual.cssContentSize.height), 8000);
      if (nova <= altura + 2) break;
      altura = nova;
    }
  }

  const captura = await comando(
    "Page.captureScreenshot",
    tela.mobile
      ? { format: "png", captureBeyondViewport: false }
      : {
          format: "png",
          captureBeyondViewport: true,
          clip: { x: 0, y: 0, width: largura, height: altura, scale: 1 },
        },
    sessionId
  );

  const destino = path.join(SAIDA, item.nome + "-" + item.tela + ".png");
  await writeFile(destino, Buffer.from(captura.data, "base64"));
  console.log(item.nome + "-" + item.tela + ".png", largura + "x" + altura);
}

socket.close();
chrome.kill("SIGTERM");
await dormir(300);
process.exit(0);
