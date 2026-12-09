const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const ts = require("typescript");

const CHAVE = "studybuddy.sessao";
const ANA = { estudante_id: "ana", token: "token-a", tipo: "Bearer" };
const BIA = { estudante_id: "bia", token: "token-b", tipo: "Bearer" };

function storage(sessao) {
  const itens = new Map(sessao ? [[CHAVE, JSON.stringify(sessao)]] : []);
  return {
    getItem: (chave) => itens.get(chave) ?? null,
    setItem: (chave, valor) => itens.set(chave, valor),
    removeItem: (chave) => itens.delete(chave),
  };
}

function navegador(atual, legada) {
  const window = new EventTarget();
  const navegacoes = [];
  Object.assign(window, {
    localStorage: storage(legada),
    sessionStorage: storage(atual),
    location: { pathname: "/plano", search: "?semana=1", assign: (destino) => navegacoes.push(destino) },
  });
  return { window, navegacoes };
}

function carregar(arquivo, { window, fetch, imports = {} }) {
  const fonte = fs.readFileSync(path.join(__dirname, "../src", arquivo), "utf8");
  const { outputText } = ts.transpileModule(fonte, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  });
  const modulo = { exports: {} };
  const importar = (nome) => Object.hasOwn(imports, nome) ? imports[nome] : require(nome);
  new Function("require", "exports", "window", "fetch", outputText)(importar, modulo.exports, window, fetch);
  return modulo.exports;
}

test("migra a sessão antiga sem deixar token no localStorage", () => {
  const { tipo, ...legada } = ANA;
  const { window } = navegador(null, legada);
  const sessao = carregar("lib/sessao.ts", { window });
  assert.deepEqual(sessao.obterSessao(), ANA);
  assert.deepEqual(JSON.parse(window.sessionStorage.getItem(CHAVE)), ANA);
  assert.equal(window.localStorage.getItem(CHAVE), null);

  const mesmoTitular = navegador(ANA, { ...ANA, token: "mais-antigo" });
  assert.deepEqual(carregar("lib/sessao.ts", mesmoTitular).obterSessao(), ANA);
  assert.equal(mesmoTitular.window.localStorage.getItem(CHAVE), null);
});

test("contas diferentes nos armazenamentos exigem novo login", () => {
  const { window } = navegador(ANA, BIA);
  const sessao = carregar("lib/sessao.ts", { window });
  assert.equal(sessao.obterSessao(), null);
  assert.equal(window.localStorage.getItem(CHAVE), null);
  assert.equal(window.sessionStorage.getItem(CHAVE), null);
});

test("o retorno após login aceita só caminhos locais", () => {
  const { sanitizarVolta } = carregar("modules/conta/volta.ts", {});
  const origin = "https://studybuddy.example";
  for (const destino of ["//evil.example/login", "/\\evil.example", "https://evil.example", "//studybuddy.example"]) {
    assert.equal(sanitizarVolta(destino, origin), "/onboarding", destino);
  }
  assert.equal(sanitizarVolta("/plano?semana=2026-11-30", origin), "/plano?semana=2026-11-30");
});

test("401 tardio e autorização explícita preservam a sessão atual", async () => {
  const { window, navegacoes } = navegador(ANA);
  const sessao = carregar("lib/sessao.ts", { window });
  let responder;
  let enviado;
  let encerramentos = 0;
  const cliente = carregar("lib/api.ts", {
    window,
    fetch: (_url, init) => new Promise((resolve) => { enviado = init.headers.get("Authorization"); responder = resolve; }),
    imports: { "./mock": {}, "./modo": { MODO: "real" }, "./sessao": sessao },
  });
  window.addEventListener(sessao.SESSAO_ENCERRADA, () => { encerramentos += 1; });
  const falha = () => new Response('{"erro":{"codigo":"SESSAO_INVALIDA","mensagem":"Sessão inválida."}}', { status: 401 });

  const antiga = cliente.api("/fluxo/materiais");
  assert.equal(enviado, "Bearer token-a");
  sessao.salvarSessao(BIA);
  responder(falha());
  await assert.rejects(antiga, { status: 401 });
  assert.deepEqual(sessao.obterSessao(), BIA);

  const explicita = cliente.api("/api/v1/eu", { headers: { Authorization: "Bearer token-a" } });
  assert.equal(enviado, "Bearer token-a");
  responder(falha());
  await assert.rejects(explicita, { status: 401 });
  assert.deepEqual(sessao.obterSessao(), BIA);

  for (const rota of ["/conta/eu", "/api/v1/auth/lgpd/consentir"]) {
    const autorizacao = cliente.api(rota);
    responder(falha());
    await assert.rejects(autorizacao, { status: 401 });
    assert.deepEqual(sessao.obterSessao(), BIA);
  }
  assert.equal(encerramentos, 0);
  assert.deepEqual(navegacoes, []);

  const atual = cliente.api("/fluxo/materiais");
  responder(falha());
  await assert.rejects(atual, { status: 401, erro: { codigo: "SESSAO_INVALIDA", mensagem: "Sessão inválida." } });
  assert.equal(sessao.obterSessao(), null);
  assert.equal(encerramentos, 1);
  assert.deepEqual(navegacoes, ["/entrar?volta=%2Fplano%3Fsemana%3D1"]);

  const semCorpo = cliente.api("/fluxo/materiais/a", { method: "DELETE" });
  responder(new Response(null, { status: 204 }));
  assert.equal(await semCorpo, undefined);
});

test("FluxoProvider remonta o estado e troca a chave por estudante no login e no logout", () => {
  const { window } = navegador(ANA);
  const sessao = carregar("lib/sessao.ts", { window });
  const { FluxoProvider } = carregar("modules/fluxo/FluxoProvider.tsx", {
    window,
    imports: { "@/lib/modo": { MODO: "real" }, "@/lib/useSessao": { useSessao: sessao.obterSessao } },
  });
  const ana = FluxoProvider({ children: null });
  sessao.salvarSessao(BIA);
  const bia = FluxoProvider({ children: null });
  sessao.limparSessao();
  const anonimo = FluxoProvider({ children: null });

  assert.equal(ana.key, "studybuddy.fluxo.v1.ana");
  assert.equal(ana.props.chave, ana.key);
  assert.equal(bia.key, "studybuddy.fluxo.v1.bia");
  assert.equal(bia.props.chave, bia.key);
  assert.equal(anonimo.props.chave, null);
  assert.notEqual(anonimo.key, bia.key);
});

test("o destino canônico permanece interno após normalizar caminhos", () => {
  const { destinoInterno } = carregar("lib/destino.ts", {});
  for (const volta of ["//evil.example", "/\\evil.example", "/plano/..//evil.example"]) {
    assert.equal(destinoInterno(volta), "/onboarding", volta);
  }
  assert.equal(destinoInterno("/plano?semana=2026-12-07#agenda"), "/plano?semana=2026-12-07#agenda");
  assert.equal(destinoInterno(null, "/"), "/");
});
