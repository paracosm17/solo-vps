"use strict";

const copy = {
  ru: {
    title: "Нагрузка сервера", credit: "Проект студии смысла.нет",
    language: "Язык", light: "Включить светлую тему", dark: "Включить тёмную тему",
    range: "Период", hour: "1 ч", day: "24 ч", week: "7 дн.",
    cpu: "Процессор", ram: "Память", inspect: "Время замера CPU и RAM",
    fast: "· 10 с", slow: "· 10 мин", gaps: "Разрыв линии — нет замеров или сменился источник.",
    help: "Наведите курсор или коснитесь графика. Стрелки ← → меняют замер, End возвращает к последнему.",
    auto: "Авто · 30 с", paused: "На паузе", toggle: "Обновлять каждые 30 секунд",
    reload: "Обновить сейчас", prev: "Предыдущий замер", next: "Следующий замер", end: "К последнему",
    live: "Последний замер", selected: "Выбранный замер", gap: "Нет замера",
    loading: "Загрузка…", fresh: "Данные актуальны", old: "Данные устарели", error: "Нет связи",
    auth: "Нужен вход", invalid: "Ошибка данных", empty: "Нет данных", outside: "Нет замеров за этот период",
    retry: "Не удалось получить историю. Повторите попытку.",
    signIn: "Войдите снова и обновите страницу.", bad: "Не удалось прочитать историю замеров.",
    last: "Последний замер", cached: "Показана сохранённая история",
  },
  en: {
    title: "Server load", credit: "A project by smisla.net studio",
    language: "Language", light: "Switch to light mode", dark: "Switch to dark mode",
    range: "Time range", hour: "1 h", day: "24 h", week: "7 d",
    cpu: "Processor", ram: "Memory", inspect: "CPU and RAM sample time",
    fast: "· 10 s", slow: "· 10 min", gaps: "Gaps indicate missing samples or a change of source.",
    help: "Hover over or tap a chart. Use ← → to step through samples and End to return to the latest.",
    auto: "Auto · 30 s", paused: "Paused", toggle: "Refresh every 30 seconds",
    reload: "Refresh now", prev: "Previous sample", next: "Next sample", end: "Latest",
    live: "Latest sample", selected: "Selected sample", gap: "No sample",
    loading: "Loading…", fresh: "Up to date", old: "Stale data", error: "Connection lost",
    auth: "Sign-in required", invalid: "Invalid data", empty: "No data", outside: "No samples in this period",
    retry: "Could not load history. Try again.",
    signIn: "Sign in again and reload the page.", bad: "Could not read sample history.",
    last: "Last sample", cached: "Showing saved history",
  },
  "zh-CN": {
    title: "服务器负载", credit: "smisla.net 工作室出品",
    language: "语言", light: "切换至浅色模式", dark: "切换至深色模式",
    range: "时间范围", hour: "1 小时", day: "24 小时", week: "7 天",
    cpu: "处理器", ram: "内存", inspect: "CPU 和内存采样时间",
    fast: "· 10 秒", slow: "· 10 分钟", gaps: "断线表示缺少采样数据或数据源已切换。",
    help: "将鼠标悬停在图表上或轻触图表。按 ← → 查看相邻采样，按 End 返回最新采样。",
    auto: "自动刷新 · 30 秒", paused: "已暂停", toggle: "每 30 秒自动刷新",
    reload: "立即刷新", prev: "上一次采样", next: "下一次采样", end: "回到最新",
    live: "最新采样", selected: "已选采样", gap: "无采样数据",
    loading: "正在加载…", fresh: "数据已更新", old: "数据已过期", error: "连接中断",
    auth: "请先登录", invalid: "数据异常", empty: "暂无数据", outside: "此时段内无采样数据",
    retry: "无法加载历史数据，请重试。", signIn: "请重新登录并刷新页面。", bad: "无法读取历史采样数据。",
    last: "上次采样", cached: "正在显示上次获取的数据",
  },
};

const $ = id => document.getElementById(id);
const all = selector => document.querySelectorAll(selector);
const plots = [...all(".plot")];
const root = document.documentElement;
const scheme = matchMedia("(prefers-color-scheme: dark)");
const step = { proc: 10000, sysstat: 600000 };
const hours = 3600000;
const refreshMs = 30000;
const slider = $("timeline");
let lang, t, dateTime, clock, precise, date, percent;
let auto = true, busy = false, overrideTheme = false;
let historyData = null, receivedAt = 0, problem = "";
let period = 24, start = 0, points = [], layout = [];
let chosen = null, hover = null;

function label(node, text) {
  node.setAttribute("aria-label", text);
  node.title = text;
}

function theme(dark) {
  root.dataset.theme = dark ? "dark" : "light";
  label($("theme"), dark ? t.light : t.dark);
}

function autoLabel() {
  $("auto").setAttribute("aria-pressed", String(auto));
  $("auto").querySelector("span").textContent = auto ? t.auto : t.paused;
  $("auto").title = t.toggle;
}

function language(code) {
  lang = code;
  t = copy[lang];
  root.lang = lang;
  document.title = t.title + " · Solo VPS";
  const utc = { timeZone: "UTC", hourCycle: "h23" };
  const hm = { hour: "2-digit", minute: "2-digit" };
  dateTime = new Intl.DateTimeFormat(lang, {
    ...utc, ...hm, second: "2-digit", day: "numeric", month: "short", year: "numeric",
  });
  clock = new Intl.DateTimeFormat(lang, { ...utc, ...hm });
  precise = new Intl.DateTimeFormat(lang, { ...utc, ...hm, second: "2-digit" });
  date = new Intl.DateTimeFormat(lang, { ...utc, day: "numeric", month: "short" });
  percent = new Intl.NumberFormat(lang, { style: "percent", maximumFractionDigits: 2 });
  all("[data-lang]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.lang === lang)));
  all("[data-text]").forEach(el => { el.textContent = t[el.dataset.text]; });
  all("[data-label]").forEach(el => {
    const text = t[el.dataset.label];
    if (el.tagName === "BUTTON") label(el, text);
    else el.setAttribute("aria-label", text);
  });
  theme(overrideTheme ? root.dataset.theme === "dark" : scheme.matches);
  autoLabel();
  render();
}

function valid(data) {
  if (!data || data.schema !== 1 || typeof data.node !== "string" || !data.node.trim() ||
      !Number.isSafeInteger(data.now_ms) || data.now_ms <= 0 || data.now_ms > 8640000000000000 ||
      data.node.length > 64 || !Array.isArray(data.points) || data.points.length > 65000) return false;
  const bp = value => Number.isInteger(value) && value >= 0 && value <= 10000;
  let last = 0;
  for (const p of data.points) {
    if (!Array.isArray(p) || p.length !== 4 || !Number.isSafeInteger(p[0]) ||
        p[0] <= last || p[0] < data.now_ms - 168 * hours || p[0] > data.now_ms || !bp(p[1]) || !bp(p[2]) ||
        (p[3] !== "proc" && p[3] !== "sysstat")) return false;
    last = p[0];
  }
  return true;
}

function updateStatus() {
  const last = historyData?.points.at(-1);
  const age = last ? historyData.now_ms - last[0] + 1000 * Math.floor((performance.now() - receivedAt) / 1000) : 0;
  const state = problem || (!historyData ? "loading" : !last ? "empty" : age > 180000 ? "old" : "fresh");
  const status = $("status");
  const text = problem && last && age > 180000 ? t[state] + " · " + t.old : t[state];
  if (status.textContent !== text) status.textContent = text;
  status.dataset.state = state;
  let info = "";
  if (last) {
    const prefix = problem ? t.cached : t.last;
    info = prefix + " · " + date.format(last[0]) + " " + precise.format(last[0]) + " UTC";
  }
  if ($("latest").textContent !== info) $("latest").textContent = info;
}

async function load() {
  if (busy) return;
  busy = true;
  $("reload").disabled = true;
  const request = new AbortController();
  const timeout = setTimeout(() => request.abort(), 12000);
  try {
    const response = await fetch("./history.json", {
      cache: "no-store", credentials: "same-origin", mode: "same-origin",
      redirect: "manual", signal: request.signal,
    });
    if ([401, 403].includes(response.status) || response.type === "opaqueredirect") {
      problem = "auth";
      historyData = null;
      chosen = null;
    } else if (!response.ok) {
      problem = "error";
    } else {
      const data = await response.json();
      if (valid(data)) {
        if (data.node !== historyData?.node) chosen = hover = null;
        historyData = data;
        receivedAt = performance.now();
        problem = "";
      } else {
        problem = "invalid";
      }
    }
  } catch (error) {
    problem = error instanceof SyntaxError ? "invalid" : "error";
  } finally {
    clearTimeout(timeout);
    busy = false;
    $("reload").disabled = false;
    render();
  }
}

function svg(tag, className, attrs = {}) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  node.setAttribute("class", className);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

function connected(a, b) {
  return a[3] === b[3] && b[0] - a[0] <= step[a[3]] * 1.5;
}

// Keep the first, lowest, highest and last reading in each pixel, in time order.
// Split before reducing so neither an outage nor a source change can be bridged.
function series(plot, metric, { x, y, bottom }) {
  const paths = { proc: [], sysstat: [] };
  const dense = points.length > plot.clientWidth * 15;
  const areas = [];
  const isolated = [];
  const xy = i => x(points[i][0]).toFixed(2) + "," + y(points[i][metric]).toFixed(2);
  for (let i = 0; i < points.length;) {
    const first = i;
    let d = "M" + xy(i);
    while (i + 1 < points.length && connected(points[i], points[i + 1])) {
      i++;
      const begin = i;
      const column = Math.floor(x(points[i][0]));
      let low = i, high = i;
      while (i + 1 < points.length && connected(points[i], points[i + 1]) &&
             Math.floor(x(points[i + 1][0])) === column) {
        i++;
        if (points[i][metric] < points[low][metric]) low = i;
        if (points[i][metric] > points[high][metric]) high = i;
      }
      for (const j of new Set([begin, Math.min(low, high), Math.max(low, high), i])) d += "L" + xy(j);
    }
    if (i === first) {
      isolated.push("M" + xy(i) + "m-2,0a2,2 0 1,0 4,0a2,2 0 1,0 -4,0");
    } else {
      paths[points[i][3]].push(d);
      areas.push(d + "V" + bottom + "H" + x(points[first][0]).toFixed(2) + "Z");
    }
    i++;
  }
  if (areas.length) plot.append(svg("path", "area", { d: areas.join("") }));
  for (const [source, lines] of Object.entries(paths)) {
    if (lines.length) plot.append(svg("path", "series " + source + (dense && source === "proc" ? " dense" : ""), { d: lines.join("") }));
  }
  if (isolated.length) plot.append(svg("path", "isolated", { d: isolated.join("") }));
}

function chart(plot, index) {
  plot.replaceChildren();
  const width = plot.clientWidth, left = 43, right = width - 7;
  const top = 10, bottom = plot.clientHeight - 10 - index * 24;
  const x = time => left + (right - left) * (time - start) / (period * hours);
  const y = bp => bottom - (bottom - top) * bp / 10000;
  const span = period * hours;
  const widths = period === 168 ? [24, 48, 72, 96] : period === 24 ? [3, 4, 6, 8, 12] : [1/6, 1/4, 1/3, 1/2];
  const spacing = period === 168 ? 85 : 70;
  const limit = Math.max(2, (right - left) / spacing);
  const interval = hours * (widths.find(n => n * limit >= period) ?? widths.at(-1));
  const grid = (x1, y1, x2, y2, style) =>
    plot.append(svg("line", "grid " + style, { x1, y1, x2, y2 }));
  function tick(text, tx, ty, anchor) {
    const el = svg("text", "tick", { x: tx, y: ty, "text-anchor": anchor });
    el.textContent = text;
    plot.append(el);
  }
  for (const level of [0, 50, 100]) {
    const at = y(level * 100);
    tick(level + "%", left - 9, at + 4, "end");
    grid(left, at, right, at, "horizontal");
  }
  for (let time = Math.ceil(start / interval) * interval; time <= start + span; time += interval) {
    const tx = x(time);
    grid(tx, top, tx, bottom, "vertical");
    const day = period === 168 || (period === 24 && time % (24 * hours) === 0);
    const labelX = Math.max(left + 12, Math.min(right - 21, tx));
    if (index) tick((day ? date : clock).format(time), labelX, bottom + 25, "middle");
  }
  series(plot, index + 1, { x, y, bottom });
  const line = svg("line", "cursor", { y1: top, y2: bottom });
  const dot = svg("circle", "sample", { r: 5.5 });
  const tip = svg("g", "tip");
  const badge = svg("rect", "badge", { width: 136, height: 26, rx: 8 });
  const caption = svg("text", "caption", { x: 68, y: 17, "text-anchor": "middle" });
  tip.append(badge, caption);
  plot.append(line, dot, tip);
  return { x, y, left, right, line, dot, tip, caption, top, bottom };
}

function lowerBound(time) {
  let lo = 0, hi = points.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (points[mid][0] < time) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

// The cursor can land in empty time. Never invent a value between two samples.
function nearest(time) {
  const next = lowerBound(time);
  const before = points[next - 1], after = points[next];
  const i = !before || (after && after[0] - time < time - before[0]) ? next : next - 1;
  const p = points[i];
  const hit = period * hours * .5 / (layout[0].right - layout[0].left);
  return Math.abs(time - p[0]) <= Math.max(step[p[3]] * .75, hit) ? i : -1;
}

function show(announce = false) {
  if (!points.length) return;
  const time = hover ?? chosen ?? points.at(-1)[0];
  const i = nearest(time);
  const p = points[i];
  const at = p ? p[0] : time;
  const when = dateTime.format(at) + " UTC";
  $("selection").textContent = !p ? t.gap : i === points.length - 1 ? t.live : t.selected;
  $("stamp").textContent = when;
  $("stamp").dateTime = new Date(at).toISOString();
  $("source").textContent = p ? p[3] : "";
  const values = ["cpu", "ram"].map((name, k) => {
    const value = p ? percent.format(p[k + 1] / 10000) : "—";
    $(name).textContent = value;
    const { line, dot, x, y, tip, caption, left, right, top, bottom } = layout[k];
    line.setAttribute("x1", x(at));
    line.setAttribute("x2", x(at));
    dot.setAttribute("visibility", p ? "visible" : "hidden");
    if (p) {
      dot.setAttribute("cx", x(at));
      dot.setAttribute("cy", y(p[k + 1]));
    }
    const probing = hover !== null || chosen !== null;
    tip.setAttribute("visibility", probing ? "visible" : "hidden");
    if (probing) {
      const tx = Math.min(right - 136, Math.max(left, x(at) - 68));
      const ty = p && p[k + 1] > 5000 ? bottom - 28 : top + 2;
      caption.textContent = precise.format(at) + " · " + value;
      tip.setAttribute("transform", "translate(" + tx + " " + ty + ")");
    }
    return name.toUpperCase() + " " + value;
  });
  const summary = [when, ...(p ? [...values, p[3]] : [t.gap])].join(" · ");
  slider.setAttribute("aria-valuetext", summary);
  slider.setAttribute("aria-valuenow", String(Math.min(points.length - 1, lowerBound(at))));
  if (announce) $("announcement").textContent = summary;
  $("prev").disabled = at <= points[0][0];
  $("next").disabled = at >= points.at(-1)[0];
  $("end").disabled = hover === null && chosen === null;
}

function redraw() {
  if (!points.length) return;
  layout = plots.map(chart);
  show();
}

function render() {
  updateStatus();
  $("node").textContent = historyData?.node ?? "";
  all("[data-hours]").forEach(b => b.setAttribute("aria-pressed", String(+b.dataset.hours === period)));
  start = (historyData?.now_ms ?? 0) - period * hours;
  points = historyData ? historyData.points.filter(p => p[0] >= start) : [];
  if (hover !== null && (!points.length || hover < start || hover > historyData.now_ms)) hover = null;
  if (chosen !== null && (!points.length || chosen < start || chosen > historyData.now_ms)) chosen = null;
  const empty = !points.length;
  $("plots").hidden = $("legend").hidden = $("help").hidden = empty;
  $("message").hidden = !empty;
  for (const source of Object.keys(step)) {
    $("legend").querySelector("." + source).hidden = !points.some(p => p[3] === source);
  }
  if (empty) {
    const errors = { auth: t.signIn, invalid: t.bad, error: t.retry };
    $("message").textContent = errors[problem] || (!historyData ? t.loading :
      historyData.points.length ? t.outside : t.empty);
    plots.forEach(plot => plot.replaceChildren());
    for (const id of ["cpu", "ram", "stamp", "selection", "source", "announcement"]) $(id).textContent = "";
    $("stamp").removeAttribute("datetime");
    slider.removeAttribute("aria-valuetext");
    layout = [];
  } else {
    slider.setAttribute("aria-valuemax", String(points.length - 1));
    redraw();
  }
}

function select(time, announce) {
  hover = null;
  chosen = time;
  show(announce);
}

function move(offset, announce = true) {
  if (!points.length) return;
  const at = hover ?? chosen ?? points.at(-1)[0];
  let i = lowerBound(at);
  if (offset > 0 && points[i]?.[0] !== at) i--;
  const next = Math.max(0, Math.min(i + offset, points.length - 1));
  select(points[next][0], announce);
}

slider.addEventListener("keydown", e => {
  if (e.altKey || e.metaKey || e.ctrlKey || !points.length) return;
  const stride = Math.max(1, Math.round(points.length / 20));
  const delta = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1,
    PageDown: -stride, PageUp: stride };
  if (e.key === "Home") select(points[0][0], false);
  else if (e.key === "End" || e.key === "Escape") select(null, false);
  else if (Object.hasOwn(delta, e.key)) move(delta[e.key], false);
  else return;
  e.preventDefault();
});

plots.forEach((plot, k) => {
  function point(e) {
    if (!layout.length) return;
    const { left, right } = layout[k];
    const px = e.clientX - plot.getBoundingClientRect().left;
    const ratio = Math.max(0, Math.min(1, (px - left) / (right - left)));
    const time = Math.round(start + ratio * period * hours);
    if (e.type === "pointerdown" || e.buttons || e.pointerType === "touch") {
      select(points[nearest(time)]?.[0] ?? time, false);
    } else {
      hover = time;
      show();
    }
  }
  plot.addEventListener("pointerdown", point);
  plot.addEventListener("pointermove", point);
  plot.addEventListener("pointerleave", () => { hover = null; show(); });
});

$("prev").addEventListener("click", () => move(-1));
$("next").addEventListener("click", () => move(1));
$("end").addEventListener("click", () => select(null, true));
$("reload").addEventListener("click", load);
$("auto").addEventListener("click", () => {
  auto = !auto;
  autoLabel();
  if (auto) load();
});
all("[data-hours]").forEach(b => b.addEventListener("click", () => {
  period = +b.dataset.hours;
  chosen = hover = null;
  render();
}));
all("[data-lang]").forEach(b => b.addEventListener("click", () => language(b.dataset.lang)));
$("theme").addEventListener("click", () => {
  overrideTheme = true;
  theme(root.dataset.theme !== "dark");
});
scheme.addEventListener("change", () => { if (!overrideTheme) theme(scheme.matches); });
const observer = new ResizeObserver(redraw);
plots.forEach(plot => observer.observe(plot));

const locale = new URLSearchParams(location.search).get("lang") || navigator.language;
language(/^zh/i.test(locale) ? "zh-CN" : /^en/i.test(locale) ? "en" : "ru");
load();
setInterval(updateStatus, 1000);
setInterval(() => { if (auto && !document.hidden) load(); }, refreshMs);
document.addEventListener("visibilitychange", () => { if (auto && !document.hidden) load(); });
