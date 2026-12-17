/* Old ↔ new criminal codes (F8): IPC ↔ BNS, CrPC ↔ BNSS, Indian Evidence Act ↔ BSA, section by section.
   The mappings come from the official MHA correspondence tables (NCRB, with sub-section detail from BPR&D) through
   /api/library/convert; each side links to the official text in the library. No AI involved. The section texts stay
   as the Acts have them; only the screen's own words are translated. */
import { $, $$, api, html, mount, raw, spinner } from "./core.js";
import { safeUrl } from "./core.js";
import { t } from "./i18n.js";

const CODES = [["", "conv.auto"], ["IPC", "IPC"], ["CrPC", "CrPC"], ["IEA", "conv.iea"], ["BNS", "BNS"], ["BNSS", "BNSS"], ["BSA", "BSA"]];
const EXAMPLES = ["302 IPC", "498A IPC", "438 CrPC", "65B Evidence Act", "103 BNS", "63 BSA"];
const NAME = { IPC: "IPC", CrPC: "CrPC", IEA: "conv.iea", BNS: "BNS", BNSS: "BNSS", BSA: "BSA" };
const NOTE = { BNS: "conv.note_bns", BNSS: "conv.note_bnss", BSA: "conv.note_bsa" };
const NEW_OF = { IPC: "BNS", CrPC: "BNSS", IEA: "BSA", BNS: "BNS", BNSS: "BNSS", BSA: "BSA" };
const codeName = (c) => (NAME[c] || c).startsWith("conv.") ? t(NAME[c]) : NAME[c] || c;

/** One provision: its reference, the heading from the library, and links to the official text. */
function provision(p) {
  const head = html`<strong>${p.display}</strong> <span class="muted">${codeName(p.code)}</span>`;
  if (!p.found) {
    return html`<div class="conv-prov">${head}<div class="small muted">${t("conv.not_in_library")}</div></div>`;
  }
  return html`<div class="conv-prov">${head}${p.heading ? html`<div class="small">${p.heading.split(" — ").slice(1).join(" — ") || p.heading}</div>` : ""}
    <div class="small"><a href="#/acts?read=${encodeURIComponent(p.doc_id)}&section=${encodeURIComponent(p.label || "")}">${t("conv.open")}</a>
      ${p.pdf_url ? html` · <a href="${safeUrl(p.pdf_url)}" target="_blank" rel="noopener">${t("acts.open_pdf")} ↗</a>` : ""}</div></div>`;
}

const STATUS = { equivalent: ["chip-ok", "conv.equivalent"], omitted: ["chip-warn", "conv.omitted"], new: ["chip-wait", "conv.new"] };

function resultRow(x, res) {
  const [cls, key] = STATUS[x.status] || ["", x.status];
  const src = x.source === "BPR&D" ? t("conv.source_bprd", { page: x.bprd_page }) : t("conv.source_ncrb");
  return html`<div class="result conv-row">
    <div class="row" style="gap:8px;flex-wrap:wrap"><span class="chip ${cls}">${t(key, { code: codeName(res.to_code) })}</span>
      ${x.whole_section ? "" : html`<span class="chip">${t("conv.partial")}</span>`}
      ${x.changed && x.status === "equivalent" ? html`<span class="chip">${t("conv.changed")}</span>` : ""}</div>
    <div class="conv-pair">
      <div>${x.from.map(provision)}</div>
      <div class="conv-arrow" aria-hidden="true">→</div>
      <div>${x.to.length ? x.to.map(provision) : html`<div class="conv-prov muted">${x.status === "new" ? t("conv.none_old", { code: codeName(res.to_code) }) : t("conv.none_new", { code: codeName(res.to_code) })}</div>`}</div>
    </div>
    ${x.changed_parts ? html`<div class="small muted">${t("conv.changed_parts", { parts: x.changed_parts.join(", ") })}</div>` : ""}
    ${x.note ? html`<div class="small muted" lang="en">${x.note}</div>` : ""}
    <div class="small muted">${t("conv.source")}: ${src}</div></div>`;
}

function render(box, res) {
  const q = res.query;
  const savings = res.savings || {};
  const savingsLink = savings.found ? html` <a href="#/acts?read=${encodeURIComponent(savings.doc_id)}&section=${encodeURIComponent(savings.label || "")}">${t("conv.open_savings", { ref: savings.display, code: codeName(savings.code) })}</a>` : "";
  const note = html`<div class="notice" role="note"><strong>${t("conv.note_title")}</strong> ${t(NOTE[NEW_OF[res.from_code]])}${savingsLink}</div>`;
  const head = html`<h3 class="conv-head">${q.display} ${codeName(res.from_code)} → ${codeName(res.to_code)}</h3>`;
  if (!res.found) {
    mount(box, html`<div class="card-b stack">${head}<div class="notice notice-red">${t("conv.not_in_table", { section: q.display, code: codeName(res.from_code) })}
      ${res.exists_in_library === false ? html` ${t("conv.not_in_act", { code: codeName(res.from_code) })}` : ""}</div>${note}</div>`);
    return;
  }
  mount(box, html`<div class="card-b stack">${head}${note}
    ${res.narrowed ? html`<div class="small muted">${t("conv.narrowed")}</div>` : ""}</div>
    ${res.results.map((x) => resultRow(x, res))}
    <div class="card-b small muted">${t("conv.sources_label")}
      ${(res.sources || []).filter((s) => s.code === NEW_OF[res.from_code]).map((s) => html` <a href="${safeUrl(s.url)}" target="_blank" rel="noopener noreferrer">${s.bprd ? "BPR&D" : "NCRB"} ↗</a>`)}
      · ${t("conv.disclaimer")}</div>`);
}

export async function converterView(box, r) {
  mount(box, html`<div class="card"><div class="card-h"><h2>${t("conv.title")}</h2></div>
    <div class="card-b small muted" style="padding-bottom:0">${t("conv.lead")}</div>
    <form class="card-b row" id="convForm" style="align-items:flex-end">
      <div style="flex:2;min-width:220px"><label class="f" for="convQ">${t("conv.input_label")}</label>
        <input type="search" id="convQ" autocomplete="off" placeholder="${t("conv.input_ph")}" value="${r.q.get("q") || ""}"></div>
      <div style="flex:1;min-width:160px"><label class="f" for="convCode">${t("conv.code")}</label>
        <select id="convCode">${CODES.map(([v, k]) => html`<option value="${v}" ${v === (r.q.get("code") || "") ? raw("selected") : ""}>${k.startsWith("conv.") ? t(k) : k}</option>`)}</select></div>
      <button class="btn" type="submit">${t("conv.convert")}</button></form>
    <div class="card-b small" style="padding-top:0"><span class="muted">${t("conv.examples")}</span>
      ${EXAMPLES.map((x) => html` <button type="button" class="chip" data-ex="${x}">${x}</button>`)}</div>
    <div id="convOut" aria-live="polite"></div></div>`);
  const run = async () => {
    const q = $("#convQ").value.trim(); if (!q) return;
    const code = $("#convCode").value;
    mount($("#convOut"), html`<div class="card-b">${spinner(t("common.searching"))}</div>`);
    try {
      const res = await api(`/api/library/convert?q=${encodeURIComponent(q)}${code ? `&code=${encodeURIComponent(code)}` : ""}`);
      render($("#convOut"), res);
    } catch (e) {
      const msg = e.code && ["no_code", "no_section", "several_codes", "unknown_code"].includes(e.code) ? t(`conv.err_${e.code}`) : e.message;
      mount($("#convOut"), html`<div class="card-b"><div class="notice notice-red">${msg}</div></div>`);
    }
  };
  $("#convForm").onsubmit = (e) => { e.preventDefault(); run(); };
  $$("[data-ex]", box).forEach((b) => { b.onclick = () => { $("#convQ").value = b.dataset.ex; $("#convCode").value = ""; run(); }; });
  if (r.q.get("q")) run();
}
