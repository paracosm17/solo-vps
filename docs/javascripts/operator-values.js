/* Local, non-secret tutorial values. No requests, cookies, or URL parameters. */
(() => {
  "use strict";
  const fields = {
    SERVER_IP: { en: "VPS IPv4", ru: "IPv4 VPS", zh: "VPS 的 IPv4 地址", valid: v => /^(\d{1,3}\.){3}\d{1,3}$/.test(v) && v.split(".").every(n => Number(n) <= 255) },
    ADMIN_USER: { en: "Administrator username", ru: "Имя администратора", zh: "管理员用户名", valid: v => /^[a-z_][a-z0-9_-]{0,31}$/.test(v) && v !== "root" },
    COOLIFY_DOMAIN: { en: "Coolify domain", ru: "Домен Coolify", zh: "Coolify 域名", valid: domain },
    APP_DOMAIN: { en: "Application domain", ru: "Домен приложения", zh: "应用域名", valid: domain },
    GITHUB_OWNER: { en: "GitHub owner", ru: "Владелец GitHub", zh: "GitHub 仓库所有者", valid: v => /^[a-zA-Z0-9][a-zA-Z0-9-]{0,38}$/.test(v) },
    APPLICATION_REPOSITORY_URL: { en: "Application repository URL", ru: "URL репозитория приложения", zh: "应用仓库地址", valid: v => /^(?:https:\/\/github\.com\/|git@github\.com:)[A-Za-z0-9-]+\/[A-Za-z0-9_.-]+$/.test(v) }
  };
  function domain(v) {
    return v.length <= 253 && v.includes(".") && v.split(".").every(s => /^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$/.test(s));
  }
  function validated(values) {
    return Object.fromEntries(Object.entries(values)
      .filter(([key, v]) => fields[key] && typeof v === "string" && fields[key].valid(v))
      .map(([key, v]) => [key, key === "GITHUB_OWNER" ? v.toLowerCase() : v]));
  }
  function render(text, supplied) {
    const values = validated(supplied);
    // Replace input statements with quoted assignments. Validation excludes shell syntax.
    for (const [key, value] of Object.entries(values)) {
      const input = new RegExp("^(\\s*)(?:printf '%s' '[^'\\n]*'; read -r|read -r -p '[^'\\n]*') " + key + "$", "gm");
      text = text.replace(input, (_, indent) => `${indent}${key}='${value}'`);
      const psNames = { SERVER_IP: "ServerIp", ADMIN_USER: "AdminUser", APPLICATION_REPOSITORY_URL: "ApplicationRepositoryUrl" };
      if (psNames[key]) {
        const psInput = new RegExp("^(\\s*)\\$" + psNames[key] + " = Read-Host '[^'\\n]*'$", "gmi");
        text = text.replace(psInput, (_, indent) => `${indent}$${psNames[key]} = '${value}'`);
      }
      text = text.replaceAll(`YOUR_${key}`, value);
    }
    const replacements = { "coolify.example.com": values.COOLIFY_DOMAIN, "app.example.com": values.APP_DOMAIN, "YOUR_GITHUB_OWNER": values.GITHUB_OWNER, "<github-owner>": values.GITHUB_OWNER };
    for (const [placeholder, value] of Object.entries(replacements)) {
      if (value) text = text.replaceAll(placeholder, value);
    }
    return text;
  }
  if (typeof module !== "undefined") module.exports = { render, validated };
  if (typeof document === "undefined") return;
  const key = "solo-vps-operator-values-v1";
  let values = {};
  try { values = validated(JSON.parse(sessionStorage.getItem(key) || "{}")); } catch { /* unavailable storage stays in memory */ }
  const originals = new WeakMap();
  function setup() {
    const article = document.querySelector(".md-content__inner");
    if (!article || article.querySelector(".solo-operator-values")) return;
    // Only show the local form where at least one substitution is possible.
    const samples = Object.fromEntries(Object.keys(fields).map(name => [name, name === "SERVER_IP" ? "192.0.2.1"
      : name === "APPLICATION_REPOSITORY_URL" ? "https://github.com/example/demo" : name.endsWith("_DOMAIN") ? "demo.example.org" : "demo"]));
    const examples = [...article.querySelectorAll("code")];
    const relevant = Object.keys(fields).filter(name =>
      examples.some(code => render(code.textContent, { [name]: samples[name] }) !== code.textContent));
    if (!relevant.length) return;
    const language = document.documentElement.lang;
    const t = (en, ru, zh) => language === "zh" ? zh : language === "ru" ? ru : en;
    const panel = document.createElement("details");
    panel.className = "solo-operator-values";
    const title = document.createElement("summary");
    title.textContent = t("Your values for commands", "Ваши значения для команд", "自定义命令参数");
    panel.append(title);
    const note = document.createElement("p");
    note.textContent = t("Values stay in this tab and are never sent. Do not enter secrets. Empty fields keep the original examples. Run each command where the guide specifies.", "Данные остаются в этой вкладке и никуда не отправляются. Не вводите секреты. Без заполнения работают исходные примеры. Команды выполняйте там, где указано в инструкции.", "这些值仅保存在当前标签页，不会发送到服务器。请勿填写密钥或密码。留空时使用原始示例。请在指南指定的位置执行命令。");
    panel.append(note);
    const inputs = new Map();
    const update = () => {
      try { sessionStorage.setItem(key, JSON.stringify(values)); } catch { /* in-memory fallback */ }
      article.querySelectorAll("code").forEach(code => {
        if (!originals.has(code)) originals.set(code, code.cloneNode(true));
        const original = originals.get(code);
        const changed = render(original.textContent, values);
        // Keep syntax highlighting when a block has no substitutions.
        if (changed === original.textContent) code.replaceChildren(...Array.from(original.cloneNode(true).childNodes));
        else code.textContent = changed;
      });
    };
    for (const [name, field] of Object.entries(fields)) {
      if (!relevant.includes(name)) continue;
      const label = document.createElement("label");
      label.textContent = field[language] || field.en;
      const input = document.createElement("input");
      input.type = "text";
      input.autocomplete = "off";
      input.spellcheck = false;
      input.value = values[name] || "";
      input.addEventListener("input", () => {
        const value = input.value.trim();
        const ok = !value || field.valid(value);
        input.setCustomValidity(ok ? "" : (t("Check the value format", "Проверьте формат значения", "请检查输入格式")));
        input.setAttribute("aria-invalid", String(!ok));
        if (value && ok) values[name] = value;
        else delete values[name];
        update();
      });
      label.append(input);
      panel.append(label);
      inputs.set(name, input);
    }
    const reset = document.createElement("button");
    reset.type = "button";
    reset.textContent = t("Clear values", "Очистить значения", "清空参数");
    reset.addEventListener("click", () => {
      values = {};
      for (const input of inputs.values()) { input.value = ""; input.setCustomValidity(""); input.setAttribute("aria-invalid", "false"); }
      update();
      try { sessionStorage.removeItem(key); } catch { /* storage unavailable */ }
    });
    panel.append(reset);
    const heading = article.querySelector("h1");
    if (heading) heading.after(panel); else article.prepend(panel);
    update();
  }
  document.addEventListener("DOMContentLoaded", setup);
  if (typeof document$ !== "undefined") document$.subscribe(setup);
})();
