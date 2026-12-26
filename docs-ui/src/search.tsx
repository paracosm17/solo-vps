import { ArrowRight, FileText, Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "./ui/button";
import { Dialog, DialogPopup, DialogTitle, DialogTrigger } from "./ui/dialog";
import { language, t } from "./language";
import { Kbd } from "./ui/kbd";

type Entry = { location: string; title: string; text: string; guide?: string };
const index = new URL(document.body.dataset.index!, location.href);
const base = new URL("../", index);
const fold = (value: string) => value.replaceAll("\u200b", "").toLowerCase().replaceAll("ё", "е");

async function loadEntries() {
  const response = await fetch(index);
  if (!response.ok) throw Error("Search unavailable");
  const { docs }: { docs: Entry[] } = await response.json();
  const template = document.createElement("template");
  const plain = (html: string) => {
    template.innerHTML = html;
    return template.content.textContent?.replace(/\s+/g, " ").trim() || "";
  };
  const guides = new Map([...document.querySelectorAll<HTMLAnchorElement>("#topics a")]
    .map(a => [a.pathname, a.textContent!.trim()]));
  return docs.filter(entry => (entry.location.match(/^(ru|zh)\//)?.[1] ?? "en") === language)
    .map(entry => {
      const path = new URL(entry.location, base).pathname;
      return { ...entry, title: plain(entry.title), text: plain(entry.text), guide: guides.get(path) };
    });
}

function matches(entries: Entry[], query: string) {
  const terms = fold(query).trim().split(/\s+/);
  if (!terms[0]) return entries.filter(e => !e.location.includes("#")).slice(0, 8);
  return entries.map(entry => {
    const title = fold(entry.title), text = fold(entry.text);
    const guide = fold(entry.guide || "");
    const isPage = !entry.location.includes("#");
    let score = isPage ? 2 : 0;
    if (title === fold(query) || (isPage && guide === fold(query))) score += 20;
    for (const term of terms) {
      if (title.includes(term)) score += 5;
      else if (guide.includes(term)) score += isPage ? 4 : 1;
      else if (text.includes(term)) score += 1;
      else return null;
    }
    const start = Math.max(0, text.indexOf(terms[0]) - 36);
    return { ...entry, score, text: (start ? "…" : "") + entry.text.slice(start) };
  }).filter(item => item !== null).sort((a,b) => b.score - a.score).slice(0, 24);
}

export function SearchBox() {
  const [entries, setEntries] = useState<Entry[]>();
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const results = useMemo(() => matches(entries || [], query), [entries, query]);
  const label = t("Search documentation", "Поиск по документации", "搜索文档");
  useEffect(() => {
    if (!open || entries) return;
    setFailed(false);
    loadEntries().then(setEntries).catch(() => setFailed(true));
  }, [open, entries]);
  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && (event.code === "KeyK" || event.key.toLowerCase() === "k")) {
        event.preventDefault();
        setOpen(true);
      }
    };
    document.addEventListener("keydown", shortcut);
    return () => document.removeEventListener("keydown", shortcut);
  }, []);
  return <Dialog open={open} onOpenChange={setOpen}>
    <DialogTrigger aria-label={label} render={<Button variant="outline" className="search-trigger" />}>
      <Search /><span>{t("Search", "Поиск", "搜索")}</span><Kbd>{navigator.platform.includes("Mac") ? "⌘ K" : "Ctrl K"}</Kbd>
    </DialogTrigger>
    <DialogPopup initialFocus={input} closeProps={{ "aria-label": t("Close", "Закрыть", "关闭") }} bottomStickOnMobile={false} className="search-panel">
      <DialogTitle className="sr-only">{label}</DialogTitle>
      <div className="search-field">
        <Search size={18}/>
        <input ref={input} placeholder={label} aria-label={label} value={query}
          role="combobox" aria-expanded="true" aria-controls="results" aria-autocomplete="list"
          aria-activedescendant={results.length ? `result-${active}` : undefined}
          onChange={e => { setQuery(e.target.value); setActive(0); document.getElementById("results")!.scrollTop = 0 }}
          onKeyDown={e => {
            if (!results.length || e.nativeEvent.isComposing) return;
            if (e.key === "Enter") document.getElementById(`result-${active}`)?.click();
            if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
            e.preventDefault();
            const next = (active + (e.key === "ArrowDown" ? 1 : -1) + results.length) % results.length;
            setActive(next);
            document.getElementById(`result-${next}`)?.scrollIntoView({block:"nearest"});
          }}/>
      </div>
      <div id="results" role="listbox" aria-label={label}>
        {results.map((item, i) => <a key={item.location} id={`result-${i}`} role="option"
          aria-selected={i === active} tabIndex={-1} onPointerMove={() => setActive(i)}
          href={new URL(item.location, base).href} onClick={() => setOpen(false)}>
          <FileText size={17}/><div>{item.guide && item.location.includes("#") && <span>{item.guide} › </span>}{item.title}<small>{item.text.slice(0, 170)}</small></div><ArrowRight size={16}/>
        </a>)}
      </div>
      {!results.length && <p role="status">{failed ? (t("Index unavailable. Reopen to retry.", "Индекс недоступен. Откройте поиск ещё раз.", "无法加载索引，请重新打开搜索。"))
        : !entries ? (t("Loading…", "Загрузка…", "正在加载…")) : (t("No results", "Ничего не найдено", "未找到结果"))}</p>}
    </DialogPopup>
  </Dialog>;
}
