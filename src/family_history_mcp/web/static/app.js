/* Family History web app. Plain JavaScript, no build step, no outside requests.
   Every string from the file is inserted with textContent, never as HTML. */
"use strict";

const view = document.getElementById("view");
const tip = document.getElementById("tooltip");
const SVGNS = "http://www.w3.org/2000/svg";
const state = { home: null, overview: null, origins: null };

// ------------------------------------------------------------------ helpers
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  append(el, kids);
  return el;
}
function s(tag, attrs, ...kids) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v);
  }
  append(el, kids);
  return el;
}
function fill(el, ...kids) { el.replaceChildren(); append(el, kids); return el; }
function append(el, kids) {
  for (const k of kids.flat(Infinity)) {
    if (k === null || k === undefined || k === false) continue;
    el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
}
async function api(path) {
  const r = await fetch(path, { headers: { Accept: "application/json" } });
  let data;
  try { data = await r.json(); } catch { throw new Error(`The app returned an unreadable answer (${r.status}).`); }
  if (!r.ok) throw new Error(data.error || `Request failed (${r.status})`);
  return data;
}
const fmt = (n) => (n === null || n === undefined ? "-" : Number(n).toLocaleString());
const pct = (a, b) => (b ? Math.round((100 * a) / b) + "%" : "-");
const enc = encodeURIComponent;
function shortDate(raw) {
  if (!raw) return "";
  const m = raw.match(/(\d{3,4})\s*$/);
  if (!m) return raw.length > 14 ? raw.slice(0, 13) + "…" : raw;
  const q = raw.trim().split(/\s+/)[0].toUpperCase();
  const pre = { ABT: "abt ", EST: "est ", CAL: "cal ", BEF: "bef ", AFT: "aft ", BET: "bet ", FROM: "from " }[q] || "";
  return pre + m[1];
}
function lifespan(p) {
  if (!p || p.possibly_living) return "";
  const b = shortDate(p.birth), d = shortDate(p.death);
  if (!b && !d) return "";
  return `${b || "?"} - ${d || "?"}`;
}
function personLink(p, extra) {
  if (!p) return h("span", { class: "muted" }, "unknown");
  if (p.possibly_living) return h("span", { class: "chip hidden-person", title: "May be living, so details are hidden" }, "Living person");
  return h("a", { href: `#/tree/${enc(p.id)}` }, p.name || p.id, extra || null);
}
function loading(msg) { fill(view, h("div", { class: "loading" }, msg || "Loading…")); }
function showError(err) {
  fill(view, h("div", { class: "card" }, h("h2", null, "Something went wrong"), h("p", { class: "error" }, err.message || String(err))));
}
function showTip(evt, ...lines) {
  fill(tip, ...lines.filter(Boolean).map((l, i) => (i === 0 ? h("strong", null, l) : h("div", null, l))));
  tip.hidden = false;
  const pad = 14, w = tip.offsetWidth, ht = tip.offsetHeight;
  let x = evt.clientX + pad, y = evt.clientY + pad;
  if (x + w > innerWidth - 8) x = evt.clientX - w - pad;
  if (y + ht > innerHeight - 8) y = evt.clientY - ht - pad;
  tip.style.left = x + "px"; tip.style.top = y + "px";
}
function hideTip() { tip.hidden = true; }
function tile(label, value, sub) {
  return h("div", { class: "card tile" }, h("div", { class: "label" }, label), h("div", { class: "value" }, value), sub ? h("div", { class: "sub" }, sub) : null);
}
function scopeSelect(value, onchange) {
  return h("label", null, "People",
    h("select", { onchange: (e) => onchange(e.target.value) },
      [["direct", "Direct ancestors"], ["blood", "All blood relatives"], ["all", "Everyone in the file"]].map(([v, t]) =>
        h("option", { value: v, selected: v === value }, t))));
}
function query() {
  const q = location.hash.split("?")[1] || "";
  return Object.fromEntries(new URLSearchParams(q));
}
function setQuery(path, params) {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v !== null && v !== undefined)).toString();
  history.replaceState(null, "", `#${path}${qs ? "?" + qs : ""}`);
}

// Horizontal bar rows. segs: [{value, color, label}] drawn left to right with a 2px gap.
function barRows(rows, { max, legend, valueText } = {}) {
  const top = max || Math.max(1, ...rows.map((r) => r.segs.reduce((a, s2) => a + s2.value, 0)));
  const grid = h("div", { class: "bars" });
  for (const r of rows) {
    const track = h("div", { class: "track" });
    const shown = r.segs.filter((sg) => sg.value > 0);
    shown.forEach((sg, i) => {
      const seg = h("div", { class: "seg" });
      seg.style.width = `calc(${(100 * sg.value) / top}% - ${i ? 2 : 0}px)`;
      seg.style.background = sg.color;
      if (i === shown.length - 1) seg.style.borderRadius = "0 4px 4px 0";
      seg.addEventListener("pointermove", (e) => showTip(e, r.name, `${sg.label}: ${fmt(sg.value)}`, r.tipExtra));
      seg.addEventListener("pointerleave", hideTip);
      track.append(seg);
    });
    const name = r.href ? h("a", { class: "name", href: r.href, title: r.name }, r.name) : h("div", { class: "name", title: r.name }, r.name);
    grid.append(name, track, h("div", { class: "val" }, valueText ? valueText(r) : fmt(r.segs[0].value)));
  }
  const out = h("div", null);
  if (legend) out.append(h("div", { class: "legend" }, legend.map(([c, t]) => h("span", null, h("span", { class: "key", style: `background:${c}` }), t))));
  out.append(grid);
  return out;
}

// ------------------------------------------------------------------ router
const routes = { "": homePage, tree: treePage, map: mapPage, temple: templePage, quality: qualityPage, search: searchPage };
async function route() {
  hideTip();
  const path = location.hash.replace(/^#\/?/, "").split("?")[0];
  const [name, ...rest] = path.split("/");
  document.querySelectorAll(".tabs a").forEach((a) => a.classList.toggle("active", a.dataset.tab === (name || "home")));
  const page = routes[name] || homePage;
  try {
    await page(rest.map(decodeURIComponent));
  } catch (err) {
    showError(err);
  }
  view.focus({ preventScroll: true });
}
addEventListener("hashchange", route);

async function ensureOverview() {
  if (!state.overview) {
    state.overview = await api("/api/overview");
    state.home = state.overview.home;
  }
  return state.overview;
}

// ------------------------------------------------------------------ home
async function homePage() {
  loading("Loading your tree… (the first load of a large file can take up to a minute)");
  const ov = await ensureOverview();
  const c = ov.counts;
  const head = h("div", { class: "page-head" },
    h("div", null,
      h("h1", null, ov.home && !ov.home.possibly_living ? `${ov.home.name}'s family` : "Your family tree"),
      h("div", { class: "muted" }, ov.home ? "Home person is set, so pages focus on your direct ancestors." : "No home person is set in the config.")));
  const tiles = h("div", { class: "grid tiles" },
    tile("Direct ancestors", fmt(c.direct_ancestors), c.direct_ancestors_visible !== null ? `${fmt(c.direct_ancestors_visible)} with details shown` : null),
    tile("Generations back", fmt(c.deepest_generation), c.deepest_generation ? "deepest recorded line" : null),
    tile("People in the file", fmt(c.people_in_file), `${fmt(c.families_in_file)} families`),
    tile("Hidden as possibly living", fmt(c.possibly_living_hidden), "no death date, possibly born in the last 110 years"));

  const otd = h("div", { class: "card" });
  renderOnThisDay(otd, ov.on_this_day);

  const ordCard = h("div", { class: "card" }, h("h2", null, "Temple ordinances recorded"));
  if (ov.ordinances) {
    ordCard.append(ordinanceBars(ov.ordinances), h("div", { class: "note" }, h("a", { href: "#/temple" }, "Open the temple page"), " for temples and who has no record yet."));
  } else ordCard.append(h("div", { class: "empty" }, "Set a home person to see this."));

  const originCard = h("div", { class: "card" }, h("h2", null, "Where your ancestors were born"), h("div", { class: "loading" }, "Loading…"));
  fill(view, h("div", { class: "stack" }, head, tiles, h("div", { class: "grid two" }, otd, h("div", { class: "stack" }, originCard, ordCard))));

  if (ov.home) {
    try {
      const o = state.origins || (state.origins = await api("/api/origins"));
      const top = o.areas.slice(0, 8);
      fill(originCard, h("h2", null, "Where your ancestors were born"),
        top.length ? barRows(top.map((a) => ({ name: a.name, href: `#/map?area=${enc(a.id)}`, segs: [{ value: a.count, color: "var(--series-1)", label: "Ancestors born here" }] })))
          : h("div", { class: "empty" }, "No birthplaces recorded."),
        h("div", { class: "note" }, `${fmt(o.with_birthplace)} direct ancestors have a birthplace. `, h("a", { href: "#/map" }, "See them on the map.")));
    } catch (err) {
      fill(originCard, h("h2", null, "Where your ancestors were born"), h("div", { class: "error" }, err.message));
    }
  } else originCard.remove();
}

function renderOnThisDay(card, data) {
  const MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
  const month = typeof data.month === "number" ? data.month : MONTHS.indexOf(String(data.month).toUpperCase()) + 1;
  const day = data.day;
  const d = new Date(2000, month - 1, day);
  const label = d.toLocaleDateString(undefined, { month: "long", day: "numeric" });
  const move = async (delta) => {
    const nd = new Date(2000, month - 1, day + delta);
    fill(card, h("div", { class: "loading" }, "Loading…"));
    try { renderOnThisDay(card, await api(`/api/on-this-day?month=${nd.getMonth() + 1}&day=${nd.getDate()}&limit=20`)); }
    catch (err) { fill(card, h("div", { class: "error" }, err.message)); }
  };
  const items = [];
  for (const b of data.births || []) items.push({ y: b.year, what: "Born", who: [b.person], date: b.date, place: b.place });
  // The same couple can be stored as several family records; show them once and say so.
  const seenM = new Map();
  for (const m of data.marriages || []) {
    const key = [m.partners.map((p) => p.id).sort().join("+"), m.date, m.place || ""].join("|");
    if (seenM.has(key)) { seenM.get(key).copies += 1; continue; }
    const it = { y: m.year, what: "Married", who: m.partners, date: m.date, place: m.place, copies: 1 };
    seenM.set(key, it); items.push(it);
  }
  for (const x of data.deaths || []) items.push({ y: x.year, what: "Died", who: [x.person], date: x.date, place: x.place });
  items.sort((a, b) => (a.y || 0) - (b.y || 0));
  const omitted = (data.births_omitted || 0) + (data.marriages_omitted || 0) + (data.deaths_omitted || 0);
  fill(card, 
    h("div", { class: "page-head", style: "margin-bottom:8px" }, h("h2", { style: "margin:0" }, `On this day: ${label}`),
      h("div", { class: "controls" }, h("button", { class: "btn", onclick: () => move(-1), "aria-label": "Previous day" }, "‹"), h("button", { class: "btn", onclick: () => move(1), "aria-label": "Next day" }, "›"))),
    items.length ? h("ul", { class: "list otd" }, items.map((it, idx) => h("li", { hidden: idx >= 12 },
      h("span", { class: "when" }, it.date),
      h("span", { class: "grow" }, h("strong", null, it.what, " "),
        it.who.map((p, i) => [i ? " and " : "", personLink(p)]),
        it.who[0] && it.who[0].relationship ? h("div", { class: "rel" }, it.who.map((p) => p.relationship).filter(Boolean).join(", ")) : null,
        it.place ? h("div", { class: "place" }, it.place) : null,
        it.copies > 1 ? h("div", { class: "small muted" }, `Recorded as ${it.copies} separate family records in the file`) : null))))
      : h("div", { class: "empty" }, "No births, marriages or deaths of your direct ancestors are recorded on this day."),
    items.length > 12 ? h("button", { class: "btn", style: "margin-top:8px", onclick: (e) => { card.querySelectorAll(".otd li[hidden]").forEach((li) => { li.hidden = false; }); e.target.remove(); } }, `Show all ${items.length}`) : null,
    omitted ? h("div", { class: "note" }, `${fmt(omitted)} more not shown.`) : null,
    h("div", { class: "note" }, "Only dates recorded to the exact day can match."));
}

// ------------------------------------------------------------------ tree
async function treePage([pid]) {
  const ov = await ensureOverview();
  const id = pid || (ov.home && ov.home.id);
  if (!id) {
    fill(view, h("div", { class: "card" }, h("h2", null, "No home person set"), h("p", null, "Search for a person by name to open their tree.")));
    return;
  }
  const q = query();
  const gens = Math.min(7, Math.max(3, parseInt(q.g || "5", 10) || 5));
  loading();
  const [ped, person] = await Promise.all([api(`/api/pedigree/${enc(id)}?generations=${gens}`), api(`/api/person/${enc(id)}`)]);
  const fanCard = h("div", { class: "card fan" });
  const panel = h("div", { class: "card person" });
  const genSel = h("select", { onchange: (e) => { location.hash = `#/tree/${enc(id)}?g=${e.target.value}`; } },
    [3, 4, 5, 6, 7].map((g) => h("option", { value: g, selected: g === gens }, `${g} generations`)));
  const head = h("div", { class: "page-head" },
    h("div", null, h("h1", null, "Family tree"), h("div", { class: "muted" }, "Click anyone to put them in the center.")),
    h("div", { class: "controls" }, h("label", null, "Show", genSel),
      ov.home && ov.home.id !== id ? h("a", { class: "btn", href: `#/tree?g=${gens}` }, "Back to home person") : null));
  fill(view, head, h("div", { class: "tree-layout" }, fanCard, panel));
  drawFan(fanCard, ped, gens);
  renderPerson(panel, person);
}

function drawFan(card, ped, gens) {
  const radii = [70];
  for (let g = 1; g <= gens; g++) radii.push(radii[g - 1] + (g <= 2 ? 74 : g <= 4 ? 98 : 100));
  const R = radii[gens], pad = 8;
  const cx = R + pad, cy = R + pad;
  const svg = s("svg", { viewBox: `0 0 ${2 * R + 2 * pad} ${R + 2 * pad + 4}`, role: "img", "aria-label": "Fan chart of ancestors" });
  const pt = (r, a) => [cx + r * Math.cos(a), cy - r * Math.sin(a)];
  const sector = (r0, r1, a0, a1) => {
    const [x0, y0] = pt(r1, a0), [x1, y1] = pt(r1, a1), [x2, y2] = pt(r0, a1), [x3, y3] = pt(r0, a0);
    const large = a0 - a1 > Math.PI ? 1 : 0;
    return `M${x0},${y0} A${r1},${r1} 0 ${large} 1 ${x1},${y1} L${x2},${y2} A${r0},${r0} 0 ${large} 0 ${x3},${y3} Z`;
  };
  const nodes = ped.nodes;
  for (let g = 0; g <= gens; g++) {
    const count = 2 ** g;
    for (let j = 0; j < count; j++) {
      const num = count + j;
      const node = nodes[num];
      const a0 = Math.PI - (j * Math.PI) / count, a1 = Math.PI - ((j + 1) * Math.PI) / count;
      const r0 = g === 0 ? 0 : radii[g - 1], r1 = radii[g];
      let d;
      if (g === 0) d = `M${cx - r1},${cy} A${r1},${r1} 0 0 1 ${cx + r1},${cy} Z`;
      else d = sector(r0, r1, a0, a1);
      const side = g === 0 ? null : num >> (g - 1) === 2 ? "f" : "m";
      let fill = "var(--surface-2)", opacity = 1;
      if (node) {
        if (node.possibly_living) fill = "var(--neutral-fill)";
        else if (side) { fill = side === "f" ? "var(--series-1)" : "var(--series-2)"; opacity = node.repeat_of ? 0.1 : 0.22; }
        else { fill = "var(--neutral-fill)"; }
      }
      const grp = s("g", { class: "seg", tabindex: node && !node.possibly_living ? 0 : null });
      grp.append(s("path", { d, fill, "fill-opacity": opacity }));
      if (node) {
        const label = node.possibly_living ? "Living person" : node.name || node.id;
        const years = lifespan(node);
        const extra = node.repeat_of ? `Appears again (also at position ${node.repeat_of})` : null;
        grp.addEventListener("pointermove", (e) => showTip(e, label, years, node.relationship, extra, node.possibly_living ? "Details hidden: may be living" : "Click to center the tree here"));
        grp.addEventListener("pointerleave", hideTip);
        if (!node.possibly_living) {
          const go = () => { hideTip(); location.hash = `#/tree/${enc(node.id)}?g=${gens}`; };
          grp.addEventListener("click", go);
          grp.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
          grp.setAttribute("aria-label", `${label} ${years}`);
        }
        const am = (a0 + a1) / 2, rm = (r0 + r1) / 2;
        if (g === 0) {
          const [first, ...restName] = splitName(label);
          grp.append(s("text", { x: cx, y: cy - 40, "text-anchor": "middle", "font-weight": 600 }, first),
            s("text", { x: cx, y: cy - 25, "text-anchor": "middle", "font-weight": 600 }, restName.join(" ")),
            s("text", { x: cx, y: cy - 9, "text-anchor": "middle", class: "sub" }, years));
        } else if (g <= 2) {
          const [x, y] = pt(rm, am);
          const maxChars = Math.floor(((a0 - a1) * rm) / 8.2);
          const [first, ...restName] = splitName(label);
          grp.append(s("text", { x, y: y - 11, "text-anchor": "middle", "font-weight": 600 }, clip(first, maxChars)),
            s("text", { x, y: y + 4, "text-anchor": "middle", "font-weight": 600 }, clip(restName.join(" "), maxChars)),
            s("text", { x, y: y + 19, "text-anchor": "middle", class: "sub" }, clip(years, maxChars)));
        } else {
          const width = r1 - r0 - 8;
          const arc = (a0 - a1) * rm;
          const deg = (-am * 180) / Math.PI;
          const flip = am > Math.PI / 2;
          const rot = flip ? deg + 180 : deg;
          const [x, y] = pt(rm, am);
          const fs = arc < 18 ? 10 : arc < 30 ? 12 : 13;
          const maxChars = Math.floor(width / (fs * 0.58));
          const t = s("g", { transform: `translate(${x},${y}) rotate(${rot})` });
          if (arc >= 2.4 * fs) {
            t.append(s("text", { x: 0, y: -2, "text-anchor": "middle", "font-size": fs, "font-weight": 600 }, clip(label, maxChars)),
              s("text", { x: 0, y: fs + 1, "text-anchor": "middle", class: "sub", "font-size": fs - 1 }, clip(years, maxChars)));
          } else {
            t.append(s("text", { x: 0, y: fs / 3, "text-anchor": "middle", "font-size": fs }, clip(label, maxChars)));
          }
          grp.append(t);
        }
      }
      svg.append(grp);
    }
  }
  fill(card, 
    h("div", { class: "legend" },
      h("span", null, h("span", { class: "key", style: "background:var(--series-1)" }), "Father's line"),
      h("span", null, h("span", { class: "key", style: "background:var(--series-2)" }), "Mother's line"),
      h("span", null, h("span", { class: "key", style: "background:var(--surface-2);border:1px solid var(--border)" }), "Not recorded"),
      h("span", null, h("span", { class: "key", style: "background:var(--neutral-fill)" }), "Hidden (may be living)")),
    svg,
    h("div", { class: "note" }, ped.note));
}
function splitName(name) {
  const parts = String(name).split(/\s+/);
  if (parts.length <= 1) return [name];
  return [parts.slice(0, -1).join(" "), parts[parts.length - 1]];
}
function clip(text, n) {
  text = String(text || "");
  return n > 2 && text.length > n ? text.slice(0, n - 1) + "…" : text;
}

function renderPerson(panel, p) {
  if (p.possibly_living) {
    fill(panel, h("h1", null, "Living person"), h("p", { class: "muted" }, p.message));
    return;
  }
  const name = p.names && p.names[0] ? p.names[0].full : p.id;
  const events = (p.events || []).map((e) => ({ ...e, when: e.date ? e.date.raw : "" }));
  const fsLink = p.familysearch_id
    ? h("a", { href: `https://www.familysearch.org/tree/person/details/${enc(p.familysearch_id)}`, target: "_blank", rel: "noopener noreferrer" }, p.familysearch_id)
    : null;
  const kids = [];
  for (const fam of p.spouses_and_children || []) {
    const famEvents = Array.isArray(fam.events) ? fam.events : [];
    kids.push(h("div", { style: "margin-top:10px" },
      h("div", null, h("strong", null, "Spouse: "), (fam.spouse || []).length ? fam.spouse.map((x, i) => [i ? ", " : "", personLink(x)]) : h("span", { class: "muted" }, "not recorded")),
      famEvents.length ? h("div", { class: "small muted" }, famEvents.map((e) => `${e.label}${e.date ? " " + e.date.raw : ""}${e.place ? ", " + e.place : ""}`).join("; ")) : null,
      typeof fam.events === "string" ? h("div", { class: "small muted" }, fam.events) : null,
      (fam.ordinances || []).length ? h("div", { class: "small muted" }, fam.ordinances.map(ordText).join("; ")) : null,
      fam.children && fam.children.length ? h("div", { class: "chips", style: "margin-top:6px" }, fam.children.map((c) => h("span", { class: c.possibly_living ? "chip hidden-person" : "chip" }, c.possibly_living ? "Living person" : personLink(c)))) : h("div", { class: "small muted" }, "No children recorded")));
  }
  fill(panel, 
    h("h1", null, name),
    h("div", { class: "muted" }, [p.relationship_to_home, p.sex === "M" ? "male" : p.sex === "F" ? "female" : null].filter(Boolean).join(" · ")),
    p.names && p.names.length > 1 ? h("div", { class: "small muted" }, "Also recorded as: ", p.names.slice(1).map((n) => n.full).join(", ")) : null,
    h("h3", null, "Life events"),
    events.length ? h("ul", { class: "list" }, events.map((e) => h("li", null, h("span", { class: "when" }, e.when || "no date"), h("span", { class: "grow" }, h("strong", null, e.label), e.value && e.value !== "Y" ? `: ${e.value}` : "", e.place ? h("div", { class: "place" }, e.place) : null))))
      : h("div", { class: "empty" }, "No events recorded."),
    h("h3", null, "Parents"),
    (p.parents || []).length ? p.parents.map((f) => h("div", { class: "chips" },
      (f.father || []).map((x) => h("span", { class: "chip" }, "Father: ", personLink(x))),
      (f.mother || []).map((x) => h("span", { class: "chip" }, "Mother: ", personLink(x))),
      f.pedigree ? h("span", { class: "small muted" }, `(${f.pedigree})`) : null)) : h("div", { class: "empty" }, "No parents recorded."),
    h("h3", null, "Spouses and children"),
    kids.length ? kids : h("div", { class: "empty" }, "None recorded."),
    h("h3", null, "Temple ordinances"),
    (p.ordinances || []).length ? h("table", null, h("thead", null, h("tr", null, h("th", null, "Ordinance"), h("th", null, "Date"), h("th", null, "Temple"))),
      h("tbody", null, p.ordinances.map((o) => h("tr", null, h("td", null, o.label.replace("LDS ", "")), h("td", { class: "num" }, o.date ? o.date.raw : "-"),
        h("td", null, o.temple_name || o.temple_code || "-", o.temple_code && !o.temple_name ? h("span", { class: "small muted" }, " (code only)") : null, o.status ? h("div", { class: "small muted" }, `Status: ${o.status}`) : null)))))
      : h("div", { class: "empty" }, "None recorded in this file."),
    (p.flags || []).length ? [h("h3", null, "Data checks"), h("ul", { class: "list" }, p.flags.map((f) => h("li", null, badge(f.severity), h("span", { class: "grow small" }, f.message))))] : null,
    (p.notes || []).length ? [h("h3", null, "Notes"), p.notes.map((n) => h("p", { class: "small", style: "white-space:pre-wrap" }, n))] : null,
    (p.sources || []).length ? [h("h3", null, "Sources"), h("ul", { class: "list" }, p.sources.map((x) => h("li", { class: "small" }, [x.title, x.page, x.text].filter(Boolean).join(", "))))] : null,
    h("h3", null, "Record"),
    h("dl", { class: "facts" }, h("dt", null, "Id in file"), h("dd", { class: "num" }, p.id), fsLink ? [h("dt", null, "FamilySearch"), h("dd", null, fsLink)] : null));
}
function ordText(o) {
  return `${o.label.replace("LDS ", "")}${o.date ? " " + o.date.raw : ""}${o.temple_name ? ", " + o.temple_name : o.temple_code ? ", " + o.temple_code : ""}`;
}
const SEV = { impossible: "Impossible", implausible: "Implausible", conflict: "Conflict", missing: "Missing", format: "Format" };
function badge(sev) { return h("span", { class: `badge sev-${sev}` }, h("span", { class: "dot" }), SEV[sev] || sev); }

// ------------------------------------------------------------------ map
let world = null;
async function mapPage() {
  loading("Loading the map…");
  const ov = await ensureOverview();
  if (!ov.home) {
    fill(view, h("div", { class: "card" }, h("h2", null, "No home person set"), h("p", null, "The map shows where your direct ancestors were born, so it needs [tree] home_person in the config.")));
    return;
  }
  const [o, w] = await Promise.all([state.origins || api("/api/origins"), world || api("/static/world.json")]);
  state.origins = o; world = w;
  const q = query();
  const maxG = Math.max(1, o.max_generation);
  const st = { gmin: clampInt(q.gmin, 1, maxG, 1), gmax: clampInt(q.gmax, 1, maxG, maxG), sel: q.area || null, table: false };

  const svg = s("svg", { role: "img", "aria-label": "Map of where direct ancestors were born" });
  const mapCard = h("div", { class: "card map-box" }, svg,
    h("div", { class: "map-zoom" },
      h("button", { onclick: () => zoomBy(0.6), "aria-label": "Zoom in" }, "+"),
      h("button", { onclick: () => zoomBy(1 / 0.6), "aria-label": "Zoom out" }, "−"),
      h("button", { onclick: () => fit(), "aria-label": "Reset view", title: "Reset view" }, "⟳")));
  const side = h("div", { class: "card" });
  const tableBox = h("div", { class: "card", hidden: true });
  const summary = h("span", { class: "muted small num" });
  const gminIn = h("input", { type: "range", min: 1, max: maxG, value: st.gmin, "aria-label": "From generation" });
  const gmaxIn = h("input", { type: "range", min: 1, max: maxG, value: st.gmax, "aria-label": "To generation" });
  const gLabel = h("span", { class: "num small" });
  const tableBtn = h("button", { class: "btn", onclick: () => { st.table = !st.table; tableBox.hidden = !st.table; tableBtn.classList.toggle("on", st.table); } }, "Table view");
  const onRange = () => {
    st.gmin = Math.min(+gminIn.value, +gmaxIn.value); st.gmax = Math.max(+gminIn.value, +gmaxIn.value);
    setQuery("/map", { gmin: st.gmin, gmax: st.gmax, area: st.sel });
    redraw();
    if (st.sel) loadPeople({ area: st.sel });
  };
  gminIn.addEventListener("input", onRange); gmaxIn.addEventListener("input", onRange);
  fill(view, 
    h("div", { class: "page-head" },
      h("div", null, h("h1", null, "Where your ancestors were born"), h("div", { class: "muted" }, summary)),
      h("div", { class: "controls" }, h("div", { class: "range-row" }, h("span", { class: "small muted" }, "Generations from"), gminIn, h("span", { class: "small muted" }, "to"), gmaxIn, gLabel), tableBtn)),
    h("div", { class: "map-layout" }, h("div", { class: "stack" }, mapCard, tableBox), side));

  // projection: plain longitude/latitude, 4 units per degree
  const K = 4, X = (lon) => (lon + 180) * K, Y = (lat) => (90 - lat) * K;
  const ring = (r) => "M" + r.map(([lo, la]) => `${X(lo).toFixed(1)},${Y(la).toFixed(1)}`).join("L") + "Z";
  const landLayer = s("g"), stateLayer = s("g"), bubbleLayer = s("g"), labelLayer = s("g");
  svg.append(landLayer, stateLayer, bubbleLayer, labelLayer);
  const unitEls = {};
  for (const u of w.units) {
    const el = s("path", { class: "land", d: u.polys.map((p) => p.map(ring).join("")).join("") });
    unitEls[u.id] = el; landLayer.append(el);
  }
  for (const sv of w.states) stateLayer.append(s("path", { class: "state", d: sv.polys.map((p) => p.map(ring).join("")).join("") }));

  let vb = { x: 0, y: 0, w: 360 * K, h: 170 * K };
  const apply = () => { svg.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`); drawBubbles(); };
  const pxScale = () => Math.max(vb.w / Math.max(1, svg.clientWidth), vb.h / Math.max(1, svg.clientHeight));
  function fit() {
    const live = o.areas.map((a) => [a, countIn(a)]).filter(([, n]) => n > 0);
    const total = live.reduce((t, [, n]) => t + n, 0);
    // Frame the places that hold most ancestors; tiny outliers stay reachable by zooming out.
    let pts = live.filter(([, n]) => n >= total * 0.01).map(([a]) => a);
    if (!pts.length) pts = live.map(([a]) => a);
    if (!pts.length) { vb = { x: 0, y: 10 * K, w: 360 * K, h: 150 * K }; apply(); return; }
    let x0 = Math.min(...pts.map((a) => X(a.lon))), x1 = Math.max(...pts.map((a) => X(a.lon)));
    let y0 = Math.min(...pts.map((a) => Y(a.lat))), y1 = Math.max(...pts.map((a) => Y(a.lat)));
    const padX = Math.max(30 * K * 0.4, (x1 - x0) * 0.2), padY = Math.max(15 * K * 0.4, (y1 - y0) * 0.25);
    x0 -= padX; x1 += padX; y0 -= padY; y1 += padY;
    const aspect = svg.clientWidth / Math.max(1, svg.clientHeight);
    let ww = x1 - x0, hh = y1 - y0;
    if (ww / hh < aspect) { const nw = hh * aspect; x0 -= (nw - ww) / 2; ww = nw; } else { const nh = ww / aspect; y0 -= (nh - hh) / 2; hh = nh; }
    vb = { x: x0, y: y0, w: ww, h: hh }; apply();
  }
  function zoomBy(f, cxv, cyv) {
    const cxx = cxv ?? vb.x + vb.w / 2, cyy = cyv ?? vb.y + vb.h / 2;
    const nw = Math.min(400 * K, Math.max(4 * K, vb.w * f)); const ff = nw / vb.w;
    vb = { x: cxx - (cxx - vb.x) * ff, y: cyy - (cyy - vb.y) * ff, w: nw, h: vb.h * ff }; apply();
  }
  svg.addEventListener("wheel", (e) => {
    e.preventDefault();
    const r = svg.getBoundingClientRect();
    zoomBy(e.deltaY < 0 ? 0.8 : 1.25, vb.x + ((e.clientX - r.left) / r.width) * vb.w, vb.y + ((e.clientY - r.top) / r.height) * vb.h);
  }, { passive: false });
  let drag = null;
  svg.addEventListener("pointerdown", (e) => { if (e.target.classList.contains("bubble")) return; drag = { x: e.clientX, y: e.clientY, vb: { ...vb } }; svg.setPointerCapture(e.pointerId); svg.classList.add("dragging"); });
  svg.addEventListener("pointermove", (e) => { if (!drag) return; const sc = pxScale(); vb = { ...drag.vb, x: drag.vb.x - (e.clientX - drag.x) * sc, y: drag.vb.y - (e.clientY - drag.y) * sc }; apply(); });
  const endDrag = () => { drag = null; svg.classList.remove("dragging"); };
  svg.addEventListener("pointerup", endDrag); svg.addEventListener("pointercancel", endDrag);

  function countIn(a) { let n = 0; for (const [g, c] of Object.entries(a.generations)) if (+g >= st.gmin && +g <= st.gmax) n += c; return n; }
  function yearsIn(a) {
    let lo = null, hi = null;
    for (const [g, [y0, y1]] of Object.entries(a.years)) if (+g >= st.gmin && +g <= st.gmax) { lo = lo === null ? y0 : Math.min(lo, y0); hi = hi === null ? y1 : Math.max(hi, y1); }
    return lo === null ? null : lo === hi ? `born in ${lo}` : `born ${lo} to ${hi}`;
  }
  function drawBubbles() {
    const rows = o.areas.map((a) => ({ a, n: countIn(a) })).filter((r) => r.n > 0).sort((p, q2) => q2.n - p.n);
    const max = rows.length ? rows[0].n : 1, sc = pxScale();
    for (const el of Object.values(unitEls)) el.classList.remove("has");
    for (const { a } of rows) for (const uid of a.unit_ids || []) unitEls[uid] && unitEls[uid].classList.add("has");
    fill(bubbleLayer); fill(labelLayer);
    const placed = [];
    const bubbles = rows.map(({ a, n }) => ({ a, cx: X(a.lon), cy: Y(a.lat), r: Math.max(4, 30 * Math.sqrt(n / max)) * sc }));
    rows.forEach(({ a, n }) => {
      const rpx = Math.max(4, 30 * Math.sqrt(n / max));
      const c = s("circle", { class: "bubble" + (st.sel === a.id ? " sel" : ""), cx: X(a.lon), cy: Y(a.lat), r: rpx * sc, tabindex: 0, "aria-label": `${a.name}: ${n} ancestors` });
      c.addEventListener("pointermove", (e) => showTip(e, a.name, `${fmt(n)} direct ancestors`, yearsIn(a), a.kind === "us_state" ? "US state" : null, "Click to list them"));
      c.addEventListener("pointerleave", hideTip);
      const pick = () => { st.sel = a.id; setQuery("/map", { gmin: st.gmin, gmax: st.gmax, area: a.id }); drawBubbles(); loadPeople({ area: a.id }); };
      c.addEventListener("click", pick);
      c.addEventListener("keydown", (e) => { if (e.key === "Enter") pick(); });
      bubbleLayer.append(c);
      if (placed.length < 8) {
        const text = `${a.name} ${fmt(n)}`;
        const bx = X(a.lon) + (rpx + 4) * sc, by = Y(a.lat) - 8 * sc, bw = text.length * 7 * sc, bh = 16 * sc;
        const hit = placed.some((p) => bx < p.x + p.w && p.x < bx + bw && by < p.y + p.h && p.y < by + bh)
          || bubbles.some((q2) => q2.a !== a && Math.hypot(q2.cx - Math.max(bx, Math.min(q2.cx, bx + bw)), q2.cy - Math.max(by, Math.min(q2.cy, by + bh))) < q2.r);
        if (!hit) {
          placed.push({ x: bx, y: by, w: bw, h: bh });
          labelLayer.append(s("text", { class: "blabel", x: bx, y: Y(a.lat) + 4 * sc, style: `font-size:${12 * sc}px;stroke-width:${3 * sc}px` }, text));
        }
      }
    });
    const total = rows.reduce((t, r) => t + r.n, 0);
    gLabel.textContent = st.gmin === st.gmax ? `gen ${st.gmin}` : `gen ${st.gmin} to ${st.gmax}`;
    summary.textContent = `${fmt(total)} direct ancestors on the map in ${fmt(rows.length)} places, generations ${st.gmin} to ${st.gmax} (1 = parents). ${fmt(o.with_birthplace - o.matched)} births are in places the map does not know; see the list.`;
    fill(tableBox, h("h2", null, "Table view"), h("div", { class: "table-wrap" }, h("table", null,
      h("thead", null, h("tr", null, h("th", null, "Place"), h("th", null, "Kind"), h("th", { class: "r" }, "Ancestors"), h("th", null, "Birth years"))),
      h("tbody", null, rows.map(({ a, n }) => h("tr", null, h("td", null, a.name), h("td", { class: "small muted" }, a.kind.replace("_", " ")), h("td", { class: "r" }, fmt(n)), h("td", { class: "small" }, yearsIn(a) || "-")))))));
  }

  async function loadPeople({ area, text }) {
    fill(side, h("div", { class: "loading" }, "Loading…"));
    try {
      const qs = area ? `area=${enc(area)}` : `text=${enc(text)}`;
      const r = await api(`/api/origins/people?${qs}&gmin=${st.gmin}&gmax=${st.gmax}&limit=200`);
      const a = area ? o.areas.find((x) => x.id === area) : null;
      fill(side, 
        h("div", { class: "page-head", style: "margin-bottom:8px" }, h("h2", { style: "margin:0" }, a ? a.name : `"${text}"`), h("button", { class: "btn", onclick: () => { st.sel = null; setQuery("/map", { gmin: st.gmin, gmax: st.gmax }); drawBubbles(); renderUnmatched(); } }, "Close")),
        h("div", { class: "small muted" }, `${fmt(r.count)} direct ancestors, generations ${st.gmin} to ${st.gmax}`),
        a && Object.keys(a.spellings).length > 1 ? h("div", { class: "note" }, "Written in the file as: ", Object.keys(a.spellings).join(", ")) : null,
        h("ul", { class: "list" }, r.people.map((x) => h("li", null, h("span", { class: "when" }, `gen ${x.generation}`),
          h("span", { class: "grow" }, personLink(x.person), h("div", { class: "rel" }, x.person.relationship || ""), h("div", { class: "place" }, `${x.event}${x.date ? " " + x.date : ""}, ${x.place}`))))),
        r.omitted ? h("div", { class: "note" }, `${fmt(r.omitted)} more not shown.`) : null);
    } catch (err) { fill(side, h("div", { class: "error" }, err.message)); }
  }
  function renderUnmatched() {
    fill(side, h("h2", null, "Not on the map"),
      h("p", { class: "small muted" }, "These birthplaces end in a name the map does not know as a current country, so they are not drawn. Add an alias in the config under [map.aliases] to place them. Nothing is guessed."),
      o.unmatched.length ? h("div", { class: "table-wrap" }, h("table", null, h("thead", null, h("tr", null, h("th", null, "Written as"), h("th", { class: "r" }, "Ancestors"))),
        h("tbody", null, o.unmatched.map((u) => h("tr", null, h("td", null, h("a", { href: "#", onclick: (e) => { e.preventDefault(); loadPeople({ text: u.text }); } }, u.text), h("div", { class: "small muted" }, u.reason)), h("td", { class: "r" }, fmt(u.count)))))))
        : h("div", { class: "empty" }, "Every birthplace is on the map."),
      h("div", { class: "note" }, o.note));
  }
  requestAnimationFrame(() => {
    fit();
    if (st.sel) loadPeople({ area: st.sel }); else renderUnmatched();
  });
}
function clampInt(v, lo, hi, dflt) { const n = parseInt(v, 10); return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : dflt; }

// ------------------------------------------------------------------ temple
const ORD_NAMES = { baptism: "Baptism", confirmation: "Confirmation", initiatory: "Initiatory", endowment: "Endowment", sealing_to_parents: "Sealing to parents", sealing_to_spouse: "Sealing to spouse" };
function ordinanceBars(by) {
  const rows = Object.entries(by).map(([k, v]) => {
    const applicable = v.recorded + v.not_recorded;
    return {
      name: ORD_NAMES[k] || k,
      segs: [{ value: v.recorded, color: "var(--series-1)", label: "Recorded" }, { value: v.not_recorded, color: "var(--neutral-fill)", label: "No record in this file" }],
      tipExtra: v.no_spouse_family_in_file ? `${fmt(v.no_spouse_family_in_file)} with no spouse in the file are left out` : null,
      applicable,
    };
  });
  return barRows(rows, { max: Math.max(...rows.map((r) => r.applicable), 1), legend: [["var(--series-1)", "Recorded"], ["var(--neutral-fill)", "No record in this file"]], valueText: (r) => pct(r.segs[0].value, r.applicable) });
}
async function templePage() {
  const q = query();
  const scope = q.scope || "direct";
  loading();
  const r = await api(`/api/ordinances?scope=${enc(scope)}`);
  const summary = h("div", { class: "card" }, h("h2", null, "Ordinances recorded"), ordinanceBars(r.by_ordinance),
    h("div", { class: "note" }, `${fmt(r.people_in_scope)} people counted. "No record in this file" does not mean the ordinance was never done; the export may have left it out. Check FamilySearch before reserving names.`));
  const temples = r.by_temple.slice(0, 15);
  const templeCard = h("div", { class: "card" }, h("h2", null, "Temples where the most ordinances were done"),
    temples.length ? barRows(temples.map((t) => ({ name: t.temple_name || `${t.temple_code} (code only)`, segs: [{ value: t.ordinances, color: "var(--series-1)", label: "Ordinances" }], tipExtra: `Code ${t.temple_code}` })))
      : h("div", { class: "empty" }, "No temples recorded."),
    h("div", { class: "note" }, `${fmt(r.unnamed_temple_codes)} temple codes are not in the bundled temple list, so they show as codes. ${fmt(r.ordinances_without_temple)} ordinances have no temple recorded.`));

  const ordSel = h("select", null, Object.entries(ORD_NAMES).map(([k, t]) => h("option", { value: k, selected: k === (q.ordinance || "endowment") }, t)));
  const modeSel = h("select", null, h("option", { value: "missing", selected: q.missing !== "0" }, "have no record of"), h("option", { value: "has", selected: q.missing === "0" }, "have a record of"));
  const templeIn = h("input", { type: "search", placeholder: "Temple (optional)", value: q.temple || "", style: "padding:5px 8px;border:1px solid var(--border);border-radius:8px;width:170px" });
  const results = h("div", null);
  const run = async () => {
    const missing = modeSel.value === "missing";
    setQuery("/temple", { scope, ordinance: ordSel.value, missing: missing ? "1" : "0", temple: missing ? "" : templeIn.value.trim() });
    fill(results, h("div", { class: "loading" }, "Loading…"));
    try {
      const params = new URLSearchParams({ scope, ordinance: ordSel.value, limit: "200" });
      if (missing) params.set("missing", "1"); else if (templeIn.value.trim()) params.set("temple", templeIn.value.trim());
      const x = await api(`/api/ordinances?${params}`);
      fill(results, 
        h("div", { class: "small muted", style: "margin:8px 0" }, `${fmt(x.count)} people${x.omitted ? `, first ${fmt(x.people.length)} shown, closest relatives first` : ""}.`),
        x.people.length ? h("div", { class: "table-wrap" }, h("table", null, h("thead", null, h("tr", null, h("th", null, "Person"), h("th", null, "Relationship"), h("th", null, missing ? "Ordinances recorded" : "Ordinance"))),
          h("tbody", null, x.people.map((m) => h("tr", null, h("td", null, personLink(m.person), h("div", { class: "small muted" }, lifespan(m.person))), h("td", { class: "small" }, m.person.relationship || ""),
            h("td", { class: "small" }, missing ? (m.ordinances_recorded.map((k) => ORD_NAMES[k]).join(", ") || "none") : m.ordinances.map(ordText).join("; ")))))))
          : h("div", { class: "empty" }, "Nobody matches."));
    } catch (err) { fill(results, h("div", { class: "error" }, err.message)); }
  };
  modeSel.addEventListener("change", () => { templeIn.disabled = modeSel.value === "missing"; });
  templeIn.disabled = modeSel.value === "missing";
  const finder = h("div", { class: "card" }, h("h2", null, "Find people"),
    h("div", { class: "controls" }, h("span", { class: "small muted" }, "People who"), modeSel, ordSel, templeIn, h("button", { class: "btn", onclick: run }, "Show")),
    results);
  fill(view, 
    h("div", { class: "page-head" }, h("div", null, h("h1", null, "Temple ordinances"), h("div", { class: "muted" }, "Baptism, confirmation, initiatory, endowment and sealings, as recorded in your file.")),
      h("div", { class: "controls" }, scopeSelect(scope, (v) => { location.hash = `#/temple?scope=${v}`; }))),
    h("div", { class: "stack" }, h("div", { class: "grid two" }, summary, templeCard), finder));
  if (q.ordinance) run();
}

// ------------------------------------------------------------------ quality
async function qualityPage() {
  const q = query();
  const scope = q.scope || "direct";
  const sev = q.sev || "impossible";
  loading("Checking dates and links…");
  const r = await api(`/api/quality?scope=${enc(scope)}&limit=500`);
  const counts = r.summary.issue_counts || {};
  const tiles = h("div", { class: "grid tiles" }, ["impossible", "implausible", "conflict", "missing", "format"].map((k) =>
    h("a", { href: `#/quality?scope=${scope}&sev=${k}`, class: "card tile", style: k === sev ? "outline:2px solid var(--ink)" : "" },
      h("div", { class: "label" }, badge(k)), h("div", { class: "value" }, fmt(counts[k] || 0)))));
  const items = r[sev] || [];
  const list = h("div", { class: "card" }, h("h2", null, `${SEV[sev]} findings`),
    items.length ? h("div", { class: "table-wrap", style: "max-height:600px" }, h("table", null, h("thead", null, h("tr", null, h("th", null, "Person"), h("th", null, "Relationship"), h("th", null, "Finding"))),
      h("tbody", null, items.map((i) => h("tr", null, h("td", null, personLink(i.person)), h("td", { class: "small" }, i.person.relationship || ""), h("td", { class: "small" }, i.message))))))
      : h("div", { class: "empty" }, "None."),
    r[`${sev}_omitted`] ? h("div", { class: "note" }, `${fmt(r[`${sev}_omitted`])} more not shown.`) : null);
  const dups = h("div", { class: "card" }, h("h2", null, `Same name, overlapping dates (${fmt(r.summary.duplicate_name_groups)})`),
    h("p", { class: "small muted" }, "Possibly the same person entered twice. Worth checking, not proof."),
    (r.duplicate_names || []).length ? h("div", { class: "table-wrap" }, h("table", null, h("tbody", null, r.duplicate_names.slice(0, 200).map((g) => h("tr", null, h("td", null, g.name),
      h("td", { class: "small" }, g.people.map((p, i) => [i ? ", " : "", h("a", { href: `#/tree/${enc(p.id)}` }, p.id), p.birth ? ` (b. ${p.birth})` : ""])))))))
      : h("div", { class: "empty" }, "None."));
  fill(view, 
    h("div", { class: "page-head" }, h("div", null, h("h1", null, "Data quality"), h("div", { class: "muted" }, `${fmt(r.summary.people_checked)} people checked. Findings only report what every recorded value supports.`)),
      h("div", { class: "controls" }, scopeSelect(scope, (v) => { location.hash = `#/quality?scope=${v}&sev=${sev}`; }))),
    h("div", { class: "stack" }, tiles, h("div", { class: "grid two" }, list, dups),
      h("div", { class: "note" }, `File: ${r.file.gedcom_version}, ${r.file.encoding}. Parser warnings: ${fmt(r.summary.parser_warnings)}. Broken links: ${fmt(r.summary.structural_issues)}. Hidden only because no dates: ${fmt(r.summary.hidden_only_because_no_dates)}.`)));
}

// ------------------------------------------------------------------ search
async function searchPage() {
  const q = query();
  const text = q.q || "";
  document.getElementById("search-input").value = text;
  if (!text) { fill(view, h("div", { class: "card" }, h("h2", null, "Search"), h("p", { class: "muted" }, "Type a name in the search box at the top."))); return; }
  loading();
  const r = await api(`/api/search?q=${enc(text)}&limit=200`);
  fill(view, h("div", { class: "page-head" }, h("div", null, h("h1", null, `Results for "${text}"`), h("div", { class: "muted" }, `${fmt(r.count)} people, closest relatives first${r.omitted ? `; first ${fmt(r.results.length)} shown` : ""}. People who may be living are never listed.`))),
    h("div", { class: "card" }, r.results.length ? h("ul", { class: "list" }, r.results.map((p) => h("li", null, h("span", { class: "grow" }, personLink(p), p.matched_name ? h("span", { class: "small muted" }, ` (recorded as ${p.matched_name.name})`) : null, h("div", { class: "rel" }, p.relationship || "")), h("span", { class: "when" }, lifespan(p)))))
      : h("div", { class: "empty" }, "Nobody matches that name.")));
}
document.getElementById("search-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const v = document.getElementById("search-input").value.trim();
  if (v) location.hash = `#/search?q=${enc(v)}`;
});

// ------------------------------------------------------------------ theme
(function theme() {
  const btn = document.getElementById("theme-toggle");
  const order = ["auto", "light", "dark"];
  const apply = (m) => {
    if (m === "auto") document.documentElement.removeAttribute("data-theme"); else document.documentElement.setAttribute("data-theme", m);
    btn.textContent = { auto: "Theme: auto", light: "Theme: light", dark: "Theme: dark" }[m];
  };
  let mode = localStorage.getItem("fh-theme") || "auto";
  apply(mode);
  btn.addEventListener("click", () => { mode = order[(order.indexOf(mode) + 1) % 3]; localStorage.setItem("fh-theme", mode); apply(mode); });
})();

route();
