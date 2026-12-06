import fs from "node:fs";

const opts = Object.fromEntries(
  process.argv.slice(2).map((arg) => {
    const [chave, ...resto] = arg.replace(/^--/, "").split("=");
    return [chave, resto.join("=") || "true"];
  }),
);

const url = opts.url;
const width = Number(opts.width ?? 1440);
const height = Number(opts.height ?? 900);
const out = opts.out;
const mobile = opts.mobile === "true" || width < 600;
const porta = opts.port ?? "9223";

const alvos = await (await fetch(`http://127.0.0.1:${porta}/json/list`)).json();
const pagina = alvos.find((alvo) => alvo.type === "page");
if (!pagina) throw new Error("Nenhuma página no Chrome de depuração.");

const ws = new WebSocket(pagina.webSocketDebuggerUrl);
let seq = 0;
const pendentes = new Map();
ws.addEventListener("message", (evento) => {
  const msg = JSON.parse(evento.data);
  if (msg.id && pendentes.has(msg.id)) {
    pendentes.get(msg.id)(msg);
    pendentes.delete(msg.id);
  }
});
await new Promise((resolve) => ws.addEventListener("open", resolve, { once: true }));

function enviar(method, params = {}) {
  return new Promise((resolve) => {
    const id = ++seq;
    pendentes.set(id, resolve);
    ws.send(JSON.stringify({ id, method, params }));
  });
}

function esperarCarregar() {
  return new Promise((resolve) => {
    const ouvir = (evento) => {
      const msg = JSON.parse(evento.data);
      if (msg.method === "Page.loadEventFired") {
        ws.removeEventListener("message", ouvir);
        setTimeout(resolve, 900);
      }
    };
    ws.addEventListener("message", ouvir);
  });
}

async function avaliar(expression) {
  return enviar("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
}

await enviar("Page.enable");
await enviar("Runtime.enable");
await enviar("Emulation.setDeviceMetricsOverride", {
  width,
  height,
  deviceScaleFactor: 1,
  mobile,
  screenWidth: width,
  screenHeight: height,
});

const carregou = esperarCarregar();
await enviar("Page.navigate", { url });
await carregou;

if (opts.seedFile) {
  await avaliar(fs.readFileSync(opts.seedFile, "utf8"));
  const recarregou = esperarCarregar();
  await enviar("Page.reload", { ignoreCache: false });
  await recarregou;
}

if (opts.acaoFile) {
  await avaliar(fs.readFileSync(opts.acaoFile, "utf8"));
  await new Promise((resolve) => setTimeout(resolve, Number(opts.espera ?? 1200)));
}

if (opts.media) {
  await enviar("Emulation.setEmulatedMedia", { media: opts.media });
}

let params = { format: "png", captureBeyondViewport: opts.full === "true" };
if (opts.full === "true") {
  const metricas = await enviar("Page.getLayoutMetrics");
  const tamanho = metricas.result.cssContentSize;
  params = {
    format: "png",
    captureBeyondViewport: true,
    clip: { x: 0, y: 0, width: tamanho.width, height: tamanho.height, scale: 1 },
  };
}

const captura = await enviar("Page.captureScreenshot", params);
fs.writeFileSync(out, Buffer.from(captura.result.data, "base64"));

const largura = await avaliar("window.innerWidth");
console.log(`${out} · viewport ${largura.result?.result?.value}px`);
ws.close();
