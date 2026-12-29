// Optional browser acceptance. Use a local Playwright Core install and a Chrome executable.
"use strict";
const {chromium} = require("playwright-core");
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {readFileSync} = require("node:fs");
const {resolve} = require("node:path");

const root = resolve(__dirname, "../../..");
const origin = "https://observer.example.com";
const csp = execFileSync("python3", ["-B", "-c",
  "from metrics.receiver import assets;print(assets('observer.example.com')[1])"],
  {cwd:root, encoding:"utf8"}).trim();
const types = new Map([["/", "text/html"], ["/charts.css","text/css"],
  ["/charts.js","application/javascript"], ["/history.json","application/json"]]);
const now = Date.now();
const points = [];
for (let i = 60479; i >= 0; --i) {
  if (i > 50000 && i % 60 || i >= 12 && i < 89) continue;
  points.push([now - 10000 * i, 7200 + Math.round(1300 * Math.sin(i/80)),
    6300 + Math.round(830 * Math.cos(i/200)), i > 50000 ? "sysstat" : "proc"]);
}
const history = {schema:1,node:"edge-long-name",now_ms:now,points};

async function verify(browser, width, colorScheme) {
  const context = await browser.newContext({viewport:{width,height:900}, colorScheme,
    serviceWorkers:"block", locale:"ru-RU"});
  const page = await context.newPage();
  const errors = [];
  page.setDefaultTimeout(8000);
  page.on("pageerror", e => errors.push(e.message));
  page.on("console", m => {
    if (/Content Security Policy|integrity|Refused to/i.test(m.text())) errors.push(m.text());
  });
  let mode = "normal";
  await context.route("**/*", async route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin || !types.has(url.pathname) || url.search || route.request().method() !== "GET") {
      errors.push(url.pathname);
      return route.abort();
    }
    let status = 200;
    let body;
    if (url.pathname === "/history.json") {
      const series = {...history};
      if (mode === "invalid") series.points = [[now,10001,800,"proc"]];
      if (mode === "stale") series.points = points.slice(-120,-40);
      if (mode === "auth") status = 403;
      if (mode === "empty") series.points = [];
      body = JSON.stringify(series);
    } else {
      const file = url.pathname === "/" ? "index.html" : url.pathname.slice(1);
      body = readFileSync(resolve(root, "metrics/view", file));
    }
    await route.fulfill({status,body,contentType:types.get(url.pathname) + "; charset=utf-8",
      headers:{"Content-Security-Policy":csp,"X-Content-Type-Options":"nosniff","Cache-Control":"private, no-store"}});
  });
  try {
    await page.goto(origin + "/");
    await page.waitForSelector('#status[data-state="fresh"]');
    await page.click("#auto");
    assert.equal(await page.getAttribute("#auto","aria-pressed"), "false");
    for (const lang of ["ru","en","zh-CN"]) {
      await page.click('[data-lang="' + lang + '"]');
      await page.waitForSelector('html[lang="' + lang + '"][data-theme="' + colorScheme + '"]');
      for (const range of [1,24,168]) {
        const selector = '[data-hours="' + range + '"]';
        await page.click(selector);
        assert.equal(await page.getAttribute(selector,"aria-pressed"),"true");
        await page.focus("#timeline");
        const end = +await page.getAttribute("#timeline","aria-valuenow");
        assert.ok(end > 200);
        await page.keyboard.press("ArrowLeft");
        assert.equal(+await page.getAttribute("#timeline","aria-valuenow"), end-1);
        await page.keyboard.press("End");
        assert.equal(+await page.getAttribute("#timeline","aria-valuenow"), end);
        assert.match(await page.getAttribute("#timeline","aria-valuetext"), /CPU.*RAM.*proc/);
        assert.equal(await page.isVisible("#legend .sysstat"), range === 168);
        const dimensions = await page.evaluate(() => ({
          overflow:document.documentElement.scrollWidth - innerWidth,
          plots:[...document.querySelectorAll("#timeline svg")].filter(s => s.clientWidth > 140 &&
            s.clientHeight > 60 && s.querySelector("path")).length
        }));
        assert.ok(dimensions.overflow <= 0 && dimensions.plots === 2, JSON.stringify({lang,range,width,dimensions}));
      }
    }
    for (const [next,state] of [["stale","old"], ["invalid","invalid"], ["auth","auth"],
                                ["empty","empty"], ["normal","fresh"]]) {
      mode = next;
      await page.click("#reload");
      await page.waitForSelector('#status[data-state="' + state + '"]');
      if (next === "auth") {
        assert.equal(await page.textContent("#node"), "");
        assert.equal(await page.textContent("#cpu"), "");
        assert.equal(await page.isVisible("#plots"), false);
      }
    }
    await page.click("#theme");
    assert.notEqual(await page.getAttribute("html","data-theme"),colorScheme);
    assert.deepEqual(errors,[]);
    console.log("PASS",width,colorScheme,"3 languages x 3 ranges, keyboard, stale, invalid, denied, empty and recovered");
  } finally {
    await context.close();
  }
}

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROME,headless:true,
    args:["--disable-background-networking","--no-first-run"]});
  try {
    for (const width of [320, 1440]) {
      for (const theme of ["light","dark"]) await verify(browser,width,theme);
    }
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e); process.exitCode=1; });
