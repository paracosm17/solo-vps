import { createRoot } from "react-dom/client";
import { useState } from "react";
import {
  ArrowRight, Check, ChevronDown, Copy, CopyX, Github,
  Globe, Moon, SquareTerminal, Sun,
} from "lucide-react";
import { Button } from "./ui/button";
import { Menu } from "@base-ui/react/menu";
import { language, t } from "./language";
import { SearchBox } from "./search";
import { enhanceShellBlocks } from "./highlight";
import "./docs.css";

const tools = document.getElementById("tools")!;
const localeOrder = ["ru", "en", "zh"];
const languages = [...document.querySelectorAll<HTMLLinkElement>('link[rel="alternate"][hreflang]')]
  .sort((a, b) => localeOrder.indexOf(a.hreflang) - localeOrder.indexOf(b.hreflang));
const names: Record<string, string> = { en: "English", ru: "Русский", zh: "简体中文" };

function LanguageMenu() {
  if (languages.length < 2) return null;
  return <Menu.Root>
    <Menu.Trigger render={<Button variant="ghost" className="language-trigger" />}
      aria-label={t("Language", "Язык", "语言")}>
      <Globe/>{language === "zh" ? "中文" : language.toUpperCase()}<ChevronDown/>
    </Menu.Trigger>
    <Menu.Portal>
      <Menu.Positioner align="end" sideOffset={8} className="language-options">
        <Menu.Popup>
          {languages.map(link => <Menu.LinkItem key={link.hreflang} href={link.href}
            hrefLang={link.hreflang} lang={link.hreflang} closeOnClick
            aria-current={link.hreflang === language ? "page" : undefined}>
            {names[link.hreflang] || link.hreflang}
            {link.hreflang === language && <Check size={18}/>}
          </Menu.LinkItem>)}
        </Menu.Popup>
      </Menu.Positioner>
    </Menu.Portal>
  </Menu.Root>;
}

function Toolbar() {
  const [dark, setDark] = useState(document.documentElement.classList.contains("dark"));
  const themeLabel = dark ? t("Light mode", "Светлая тема", "浅色模式") : t("Dark mode", "Тёмная тема", "深色模式");
  return <>
    <SearchBox/>
    <Button variant="ghost" size="icon" aria-label="GitHub" title="GitHub" render={<a href={tools.dataset.repo}/>}>
      <Github/>
    </Button>
    <span className="divider"/>
    <LanguageMenu/>
    <Button variant="ghost" size="icon" aria-label={themeLabel} title={themeLabel} onClick={() => {
      document.documentElement.classList.toggle("dark", !dark);
      try { localStorage.setItem("solo-theme", dark ? "light" : "dark") } catch {}
      setDark(!dark);
    }}>{dark ? <Sun/> : <Moon/>}</Button>
  </>;
}

function overview() {
  const actions = document.querySelector<HTMLElement>(".intro-actions");
  if (!actions) return;
  const [start, cli] = [...actions.querySelectorAll("a")];
  if (!start || !cli) return;
  createRoot(actions).render(<>
    <Button size="xl" render={<a href={start.href}/>}>{start.textContent}<ArrowRight/></Button>
    <Button size="xl" variant="outline" render={<a href={cli.href}/>}><SquareTerminal/>{cli.textContent}</Button>
  </>);
}

function CopyButton({ code }: { code: Element }) {
  const [state, setState] = useState<"ready" | "copied" | "failed">("ready");
  const label = state === "ready" ? t("Copy", "Копировать", "复制") : state === "copied"
    ? t("Copied", "Скопировано", "已复制") : t("Copy the selected text", "Скопируйте выделенный текст", "请复制所选文字");
  async function copy() {
    try {
      await navigator.clipboard.writeText(code.textContent!.replace(/\n$/, ""));
      setState("copied");
    } catch {
      window.getSelection()?.selectAllChildren(code);
      setState("failed");
    }
    window.setTimeout(() => setState("ready"), 1800);
  }
  return <Button variant="ghost" size="icon-sm" aria-label={label} title={label} onClick={copy}>
    {state === "ready" ? <Copy/> : state === "copied" ? <Check/> : <CopyX/>}
    <span className="sr-only" aria-live="polite">{label}</span>
  </Button>;
}

function enhanceArticle() {
  enhanceShellBlocks();
  document.querySelectorAll("article table").forEach(table => {
    const wrap = document.createElement("div");
    wrap.className = "table-scroll";
    table.before(wrap);
    wrap.append(table);
  });
  document.querySelectorAll<HTMLElement>(".highlight").forEach(block => {
    const code = block.querySelector("pre > code");
    if (!code || block.matches(".no-copy") || code.matches(".no-copy")) return;
    const container = document.createElement("div");
    container.className = "copy";
    block.append(container);
    createRoot(container).render(<CopyButton code={code}/>);
  });
  const tabs = document.querySelectorAll<HTMLInputElement>(".tabbed-set > input");
  function select(label: string) {
    for (const tab of tabs) {
      if (tab.labels?.[0]?.textContent === label) tab.checked = true;
    }
  }
  try { select(sessionStorage.getItem("solo-shell") || "") } catch {}
  for (const tab of tabs) tab.addEventListener("change", () => {
    const label = tab.labels![0].textContent!;
    const before = tab.parentElement!.getBoundingClientRect().top;
    select(label);
    window.scrollBy(0, tab.parentElement!.getBoundingClientRect().top - before);
    if (label === "Linux" || label === "Windows PowerShell") {
      try { sessionStorage.setItem("solo-shell", label) } catch {}
    }
  });
}

function navigation() {
  const rail = document.getElementById("rail")!;
  const topics = document.getElementById("topics")!;
  const menu = document.querySelector<HTMLDialogElement>("#mobile-nav")!;
  const active = topics.querySelector<HTMLElement>("[aria-current]");
  const reveal = () => {
    if (active && active.offsetTop > topics.clientHeight - 40) topics.scrollTop = active.offsetTop - topics.clientHeight / 3;
  };
  reveal();
  document.getElementById("browse")!.onclick = () => {
    menu.append(topics);
    menu.showModal();
    reveal();
  };
  menu.onclick = e => { if (e.target === menu && e.clientX > menu.clientWidth) menu.close() };
  menu.onclose = () => { rail.append(topics); reveal() };
  matchMedia("(min-width: 1000px)").addEventListener("change", () => menu.close());
  const dropdown = document.querySelector<HTMLDetailsElement>(".mobile-index");
  dropdown?.querySelector("nav")?.addEventListener("click", () => dropdown.open = false);

  const links = [...document.querySelectorAll<HTMLAnchorElement>(".page-toc nav a")];
  if (!links.length) return;
  const sections = links.map(a => document.getElementById(decodeURIComponent(a.hash.slice(1))));
  let current = -1;
  function highlight() {
    let next = 0;
    sections.forEach((section, i) => {
      if (section && section.getBoundingClientRect().top <= 120) next = i;
    });
    if (innerHeight + scrollY >= document.documentElement.scrollHeight - 2) next = links.length - 1;
    if (next === current) return;
    links[current]?.removeAttribute("aria-current");
    current = next;
    const link = links[next];
    link.setAttribute("aria-current", "location");
    const parent = link.parentElement!;
    if (link.offsetTop < parent.scrollTop || link.offsetTop + link.offsetHeight > parent.scrollTop + parent.clientHeight)
      parent.scrollTop = link.offsetTop - parent.clientHeight / 3;
  }
  highlight();
  window.addEventListener("scroll", highlight, { passive: true });
  window.addEventListener("resize", highlight);
}

createRoot(tools).render(<Toolbar/>);
overview();
enhanceArticle();
navigation();
