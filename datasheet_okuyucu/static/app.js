const $ = (id) => document.getElementById(id);
const ELECTRICAL = ["parameter", "symbol", "min", "typ", "max", "unit", "condition", "section", "page"];
const COLUMNS = { voltage: ELECTRICAL, current: ELECTRICAL, pins: ["pin", "name", "type", "description", "note", "page"] };
const SECTIONS = ["abs_max", "recommended", "electrical"];
const NUMERIC = ["min", "typ", "max", "page"];

let strings, lang, files = [], active = null, tab = "voltage";
const t = (key) => strings[lang][key] ?? key;

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function setLang(next) {
  lang = strings[next] ? next : "tr";
  try { localStorage.setItem("lang", lang); } catch {}
  document.documentElement.lang = lang;
  document.title = t("title");
  document.querySelectorAll("[data-t]").forEach((n) => (n.textContent = t(n.dataset.t)));
  document.querySelectorAll("[data-label]").forEach((n) => n.setAttribute("aria-label", t(n.dataset.label)));
  document.querySelectorAll("[data-placeholder]").forEach((n) => (n.placeholder = t(n.dataset.placeholder)));
  $("langs").replaceChildren(...Object.keys(strings).map((code) => {
    const b = el("button", { textContent: strings[code].lang_name, lang: code, onclick: () => setLang(code) });
    b.setAttribute("aria-pressed", code === lang);
    return b;
  }));
  const chosen = $("section").value;
  $("section").replaceChildren(new Option(t("all_sections"), ""), ...SECTIONS.map((s) => new Option(t(s), s)));
  $("section").value = chosen;
  render();
}

function render() {
  $("main").hidden = !files.length;
  $("files").replaceChildren(...files.map((f) => {
    const status = f.error ? t(f.error) : f.result ? t("page_count").replace("{n}", f.result.pages) : t("reading");
    const pick = el("button", { className: "pick", onclick: () => { active = f; render(); } },
      el("span", { textContent: f.name }), el("small", { textContent: status, className: f.error ? "bad" : "" }));
    if (f === active) pick.setAttribute("aria-current", "true");
    const remove = el("button", { textContent: "×", title: t("remove"), onclick: () => removeFile(f) });
    remove.setAttribute("aria-label", `${t("remove")}: ${f.name}`);
    return el("div", { className: "file" + (f === active ? " active" : "") }, pick, remove);
  }));

  const result = active?.result;
  const empty = !result || result.warnings.some((w) => w === "no_text" || w === "nothing_found");
  const notes = active?.error ? [active.error] : (result?.warnings ?? []).map((w) => "warn_" + w);
  $("warnings").replaceChildren(...notes.map((n) => el("p", { textContent: t(n) })));
  if (result?.unread_pages.length) {
    const note = el("p", {}, t("warn_unread"));
    for (const n of result.unread_pages) note.append(" ", pageLink(n));
    $("warnings").append(note);
  }
  $("view").hidden = empty;
  if (empty) return;

  $("tabs").replaceChildren(...Object.keys(COLUMNS).map((k) => {
    const b = el("button", { textContent: `${t(k)} (${result[k].length})`, onclick: () => { tab = k; render(); } });
    b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", k === tab);
    return b;
  }));
  $("section").hidden = tab === "pins";
  renderRows();
}

function pageLink(n) {
  return el("a", { href: `${active.url}#page=${n}`, target: "_blank", textContent: n, title: t("open_page") });
}

function renderRows() {
  const all = active.result[tab], query = $("search").value.trim().toLowerCase(), section = $("section").value;
  // Hiçbir satırda dolu olmayan sütunları gösterme (ör. sembol sütunu olmayan datasheet)
  const columns = COLUMNS[tab].filter((c) => !["symbol", "condition", "type", "note"].includes(c) || all.some((r) => r[c]));
  const rows = all.filter((r) => (tab === "pins" || !section || r.section === section)
    && (!query || columns.some((c) => String(c === "section" ? t(r[c]) : r[c]).toLowerCase().includes(query))));

  $("head").replaceChildren(el("tr", {}, ...columns.map((c) =>
    el("th", { textContent: t(c), scope: "col", className: NUMERIC.includes(c) ? "num" : "" }))));
  $("body").replaceChildren(...rows.map((r) => el("tr", {}, ...columns.map((c) => {
    if (c === "page") {
      return el("td", { className: "num" }, pageLink(r.page));
    }
    return el("td", {
      textContent: c === "section" ? t(r[c]) : r[c],
      className: NUMERIC.includes(c) ? "num" : c === "section" ? `section ${r[c]}` : c,
    });
  }))));
  if (!rows.length) {
    $("body").append(el("tr", {}, el("td", { className: "empty", colSpan: columns.length, textContent: t(all.length ? "no_match" : "no_rows") })));
  }
}

function removeFile(f) {
  URL.revokeObjectURL(f.url);
  files = files.filter((x) => x !== f);
  if (active === f) active = files[0] ?? null;
  render();
}

async function addFiles(list) {
  const added = [...list].map((file) => ({ file, name: file.name, url: URL.createObjectURL(file) }));
  if (!added.length) return;
  files.push(...added);
  active = added[0];
  render();
  for (const f of added) { // sırayla: büyük PDF'ler belleği doldurmasın
    const form = new FormData();
    form.append("pdf", f.file);
    try {
      const res = await fetch("/api/extract", { method: "POST", body: form });
      const data = await res.json();
      if (res.ok) f.result = data; else f.error = data.error;
    } catch {
      f.error = "err_server";
    }
    render();
  }
}

async function download(format) {
  const f = active;
  try {
    const res = await fetch(`/api/export/${format}`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ results: [f.result], lang, kind: tab }),
    });
    if (!res.ok) throw new Error(res.status);
    const url = URL.createObjectURL(await res.blob());
    const stem = f.name.replace(/\.pdf$/i, "");
    el("a", { href: url, download: format === "csv" ? `${stem}.${tab}.${lang}.csv` : `${stem}.${lang}.xlsx` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  } catch {
    $("warnings").replaceChildren(el("p", { textContent: t("err_server") }));
  }
}

$("input").onchange = (e) => { addFiles(e.target.files); e.target.value = ""; };
$("search").oninput = renderRows;
$("section").onchange = renderRows;
$("xlsx").onclick = () => download("xlsx");
$("csv").onclick = () => download("csv");
addEventListener("dragover", (e) => { e.preventDefault(); $("drop").classList.add("over"); });
addEventListener("dragleave", (e) => { if (!e.relatedTarget) $("drop").classList.remove("over"); });
addEventListener("drop", (e) => { e.preventDefault(); $("drop").classList.remove("over"); addFiles(e.dataTransfer.files); });

fetch("/static/i18n.json").then((r) => r.json()).then((data) => {
  strings = data;
  let saved = null;
  try { saved = localStorage.getItem("lang"); } catch {}
  const asked = new URLSearchParams(location.search).get("lang"); // --lang ile açıldıysa
  history.replaceState(null, "", "/");
  setLang(asked ?? saved ?? "tr");
});
