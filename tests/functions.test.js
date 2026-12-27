// Run: node --test tests/functions.test.js
const test = require("node:test");
const assert = require("node:assert");
const path = require("node:path");

process.env.ODDS_API_KEY = "test-key";
global.fetch = async () => ({ ok: false, status: 401, headers: { get: () => null }, json: async () => ({}) });
console.log = console.warn = () => {};

const fn = (name) => require(path.join(__dirname, "..", "netlify", "functions", name)).handler;
const get = (query = {}, ip = "1.1.1.1") => ({ httpMethod: "GET", headers: { "client-ip": ip }, queryStringParameters: query });

test("kelly rejects bad numbers", async () => {
  for (const q of [{ prob: "abc" }, { prob: "7" }, { prob: "-0.1" }, { odds: "0" }, { odds: "1" },
    { odds: "Infinity" }, { odds: "2abc" }, { bankroll: "-1" }, { fraction: "-1" }]) {
    const r = await fn("kelly")(get(q));
    assert.strictEqual(r.statusCode, 400, JSON.stringify(q));
    assert.strictEqual(JSON.parse(r.body).ok, false);
  }
});

test("kelly valid input", async () => {
  const r = await fn("kelly")(get({ prob: "0.55", odds: "2", bankroll: "1000", fraction: "0.25" }));
  assert.strictEqual(JSON.parse(r.body).stake, 25);
});

test("picks passes on a matches failure instead of returning no picks", async () => {
  for (let i = 0; i < 120; i++) await fn("matches")(get({}, "2.2.2.2"));
  const r = await fn("picks")(get({}, "2.2.2.2"));
  assert.strictEqual(r.statusCode, 429);
  assert.strictEqual(JSON.parse(r.body).ok, false);
});

test("public summary reports failure instead of zero totals", async () => {
  for (let i = 0; i < 240; i++) await fn("matches")({ httpMethod: "GET", headers: {}, queryStringParameters: { public: "1" } });
  const r = await fn("publicSummary")();
  assert.strictEqual(r.statusCode, 429);
  assert.strictEqual(JSON.parse(r.body).ok, false);
});

// The dashboard is served by both Netlify and python app.py, whose match rows differ in shape.
const html = require("node:fs").readFileSync(path.join(__dirname, "..", "public", "index.html"), "utf8");
const normalizeMatchRow = new Function(`${html.match(/function normalizeMatchRow[\s\S]*?\r?\n}/)[0]}; return normalizeMatchRow;`)();

const localRow = {
  home: "Arsenal", away: "Chelsea", league: "soccer_epl", league_name: "Premier League",
  time: "2026-12-27T19:00:00+00:00", pH: 47.4, pD: 27.5, pA: 25.1, pO25: 52.9, xg_home: 1.645, xg_away: 1.148,
  best_home_odds: 2.1, best_draw_odds: 3.4, best_away_odds: 3.6, best_home_bk: "A", best_draw_bk: "B", best_away_bk: "C",
};

test("dashboard keeps the local app's odds, probabilities and xG", () => {
  const { leagueName, country, modelReady, ...kept } = normalizeMatchRow(localRow);
  assert.strictEqual(modelReady, true);
  assert.strictEqual(leagueName, "Premier League");
  const { league_name, ...expected } = localRow;
  assert.deepStrictEqual(kept, expected);
});

test("dashboard shows no model numbers for a local row without odds", () => {
  const r = normalizeMatchRow({ ...localRow, best_home_odds: 0, best_draw_odds: 0, best_away_odds: 0 });
  assert.strictEqual(r.modelReady, false);
  assert.strictEqual(r.pH, null);
  assert.strictEqual(r.best_home_odds, null);
});
