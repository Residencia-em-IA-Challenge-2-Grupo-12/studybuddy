const opts = Object.fromEntries(process.argv.slice(2).map((a) => { const [k, ...r] = a.replace(/^--/, "").split("="); return [k, r.join("=") || "true"]; }));
const alvos = await (await fetch("http://127.0.0.1:9223/json/list")).json();
const pagina = alvos.find((a) => a.type === "page");
const ws = new WebSocket(pagina.webSocketDebuggerUrl);
let seq = 0; const pend = new Map();
ws.addEventListener("message", (e) => { const m = JSON.parse(e.data); if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); } });
await new Promise((r) => ws.addEventListener("open", r, { once: true }));
const enviar = (method, params = {}) => new Promise((r) => { const id = ++seq; pend.set(id, r); ws.send(JSON.stringify({ id, method, params })); });
await enviar("Page.enable"); await enviar("Runtime.enable");
await enviar("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true, screenWidth: 390, screenHeight: 844 });
const carregou = new Promise((r) => { const o = (e) => { const m = JSON.parse(e.data); if (m.method === "Page.loadEventFired") { ws.removeEventListener("message", o); setTimeout(r, 900); } }; ws.addEventListener("message", o); });
await enviar("Page.navigate", { url: opts.url }); await carregou;
if (opts.seedFile) { const fs = await import("node:fs"); await enviar("Runtime.evaluate", { expression: fs.readFileSync(opts.seedFile, "utf8") }); const r2 = new Promise((r) => { const o = (e) => { const m = JSON.parse(e.data); if (m.method === "Page.loadEventFired") { ws.removeEventListener("message", o); setTimeout(r, 900); } }; ws.addEventListener("message", o); }); await enviar("Page.reload"); await r2; }
const res = await enviar("Runtime.evaluate", { expression: '({ viewport: window.innerWidth, scrollWidth: document.documentElement.scrollWidth, overflow: [...document.querySelectorAll("*")].filter(el => { const r = el.getBoundingClientRect(); return (r.right > window.innerWidth + 1 || r.left < -1) && !el.classList.contains("pular"); }).slice(0, 5).map(el => ({ tag: el.tagName, cls: String(el.className) })) })', returnByValue: true });
console.log(opts.url, JSON.stringify(res.result?.result?.value));
ws.close();
