// Dvara's owner page: draws what /api says, and nothing else. Every value
// goes in as text (textContent), never as markup: what a person typed is
// shown, it is never run. The key arrives after "#" in the address, is
// kept in this browser, and leaves the address bar at once.
"use strict";

const KEY = "dvara.page.token";
const EVERY = 15000;
const $ = (id) => document.getElementById(id);

function keep(token) {
  try { localStorage.setItem(KEY, token); } catch (_) { /* private window */ }
}
function kept() {
  try { return localStorage.getItem(KEY) || ""; } catch (_) { return ""; }
}

function takeToken() {
  const fresh = new URLSearchParams(location.hash.slice(1)).get("token");
  if (fresh) {
    keep(fresh);
    history.replaceState(null, "", location.pathname + location.search);
    return fresh;
  }
  return kept();
}

const token = takeToken();

function h(spec, attrs, ...kids) {
  const [tag, ...classes] = spec.split(".");
  const el = document.createElement(tag || "div");
  if (classes.length) el.className = classes.filter(Boolean).join(" ");
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "on") el.addEventListener("click", v);
    else if (v !== undefined && v !== null && v !== false) el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false || kid === "") continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

class Unauthorized extends Error {}

async function api(path, payload) {
  let res;
  const init = { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" };
  if (payload !== undefined) {
    init.method = "POST";
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(payload);
  }
  try {
    res = await fetch(path, init);
  } catch (_) {
    throw new Error("the browser couldn't reach the page's server. Is dvara page " +
                    "still running? An ad blocker can also stop its requests.");
  }
  if (res.status === 401) throw new Unauthorized();
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || `${res.status}`);
  return body;
}

/* -- words ---------------------------------------------------------------------- */

const many = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
const and = (names) => names.length < 2 ? names.join("")
  : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
const capital = (s) => s ? s[0].toUpperCase() + s.slice(1) : "";
const sentence = (s) => { const t = capital(String(s || "").trim()); return !t || /[.!?]$/.test(t) ? t : `${t}.`; };
const usd = (n) => (n < 0.01 && n > 0 ? `$${n.toFixed(4)}` : `$${n.toFixed(2)}`);

function ago(iso) {
  const then = Date.parse(iso || "");
  if (Number.isNaN(then)) return iso || "";
  const s = Math.max(0, (Date.now() - then) / 1000);
  if (s < 90) return "just now";
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 129600) return `${many(Math.round(s / 3600), "hour")} ago`;
  if (s < 86400 * 45) return `${many(Math.round(s / 86400), "day")} ago`;
  return new Date(then).toLocaleDateString();
}
function soon(iso) {
  const then = Date.parse(iso || "");
  if (Number.isNaN(then)) return iso || "";
  const s = (then - Date.now()) / 1000;
  if (s < 0) return "due now";
  if (s < 5400) return `in ${Math.max(1, Math.round(s / 60))} min`;
  if (s < 129600) return `in ${many(Math.round(s / 3600), "hour")}`;
  return new Date(then).toLocaleString([], { weekday: "short", month: "short", day: "numeric",
                                             hour: "2-digit", minute: "2-digit" });
}
const when = (iso, words = ago) => h("time", { "data-at": iso, "data-words": words === soon ? "soon" : null,
  title: iso && !Number.isNaN(Date.parse(iso)) ? new Date(iso).toLocaleString() : null }, words(iso));

function size(n) {
  if (n < 1024) return many(n, "byte");
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

// a turn on a model with no price is counted, never added as $0.00
function turns(n, unpriced) {
  if (!unpriced) return many(n, "turn");
  return unpriced === n ? `${many(n, "turn")} with no price (local model)`
    : `${many(n, "turn")}, ${unpriced} with no price`;
}

// "mcp__gmail__search_threads" is Gmail, search threads; the tool's own
// name stays on hover
function toolName(name) {
  const parts = String(name).split("__");
  const said = (s) => capital(s.replace(/[_-]+/g, " ").trim());
  if (parts[0] !== "mcp" || parts.length < 3) return said(name);
  const tool = parts.slice(2).join(" ").replace(/_/g, " ");
  return `${said(parts[1])}, ${tool === "*" ? "every tool" : tool}`;
}

/* -- drawn again only when what is shown changed, so what you opened stays ------- */

const drawn = {};
function changed(name, ...what) {
  const sig = JSON.stringify(what);
  if (drawn[name] === sig) return false;
  drawn[name] = sig;
  return true;
}
// Drawn again with the keyboard's place kept: what had it is found by its key.
function put(box, ...kids) {
  const was = box.contains(document.activeElement) ? document.activeElement : null;
  const key = was?.dataset.key;
  box.replaceChildren(...kids.flat());
  const next = was?.isConnected ? was
    : key && [...box.querySelectorAll("[data-key]")].find((x) => x.dataset.key === key);
  if (next) next.focus({ preventScroll: true });
}

/* -- the door --------------------------------------------------------------------- */

let door = {};

function drawStatus(st) {
  door = st;
  $("state-line").replaceChildren(...(st.serving
    ? ["The door is open", ...(st.since ? [". It opened ", when(st.since)] : []), "."]
    : ["The door is shut, so nobody is being answered. ", h("code", {}, "dvara serve"), " opens it."]));
  if (changed("troubles", st.problems)) {
    $("troubles").replaceChildren(...(st.problems || []).map((p) => h("p.note.bad", {}, sentence(p))));
  }
}

/* -- waiting for you -----------------------------------------------------------------
   Each question is drawn once and kept while it waits: a choice half made on
   a held turn must survive the next look, whatever else arrives. A turn being
   carried on is kept until its answer is read. */

const cards = new Map();       // id -> { node, busy }

function settle(card, say, buttons, run) {
  return async (words, ...args) => {
    card.busy = true;
    buttons.forEach((b) => { b.disabled = true; });
    say.replaceChildren(words);
    try {
      const done = await run(...args);
      say.replaceChildren(...[done].flat());
      buttons.forEach((b) => b.remove());
      return true;
    } catch (err) {
      say.replaceChildren(h("span.err", {}, `That didn't go through: ${err.message}`));
      buttons.forEach((b) => { b.disabled = false; });
      card.busy = false;
      return false;
    }
  };
}

function askCard(a) {
  const card = { busy: false };
  const say = h("p.meta", { role: "status" });
  const yes = h("button.btn.main", { type: "button" }, "Allow");
  const no = h("button.btn", { type: "button" }, "Refuse");
  // Only on a question asked because the agent read something you didn't
  // write: yes, and don't ask again this task unless it reads more.
  const all = a.for_turn ? h("button.btn", { type: "button" }, "Allow all for this task") : null;
  const buttons = [yes, no, all].filter(Boolean);
  const answer = settle(card, say, buttons, async (approve, forTurn) => {
    await api(`/api/asks/${encodeURIComponent(a.id)}`, { approve, for_turn: forTurn });
    setTimeout(() => { card.busy = false; }, 4000);      // long enough to read
    return forTurn ? "Allowed, and the rest of this task. It carries on."
      : approve ? "Allowed. It carries on." : "Refused.";
  });
  yes.addEventListener("click", () => answer("Allowing…", true, false));
  no.addEventListener("click", () => answer("Refusing…", false, false));
  if (all) all.addEventListener("click", () => answer("Allowing…", true, true));
  card.node = h("article.ask", {},
    h("p.text", { title: a.tool }, `${capital(a.agent)} wants to use ${toolName(a.tool)}`),
    h("p.meta", {}, "Asked ", when(a.asked_at), toolName(a.tool) === capital(a.tool) ? "" : [", ", h("code", {}, a.tool)]),
    a.picture && /^[A-Za-z0-9+/=]+$/.test(a.picture)
      ? h("img", { src: `data:image/png;base64,${a.picture}`,
                   alt: "the phone's screen; what it would tap is ringed" }) : null,
    h("p.what", {}, a.summary),
    h("div.ops", {}, buttons), say);
  return card;
}

function holdCard(hd) {
  const card = { busy: false };
  const choice = {};
  const say = h("p.meta", { role: "status" });
  const go = h("button.btn.main", { type: "button" }, "Carry on");
  const rows = hd.calls.map((c) => {
    const name = `hold-${hd.id}-${c.id}`;
    const allow = h("input", { type: "radio", name, value: "allow" });
    const refuse = h("input", { type: "radio", name, value: "refuse" });
    const why = h("input", { type: "text", placeholder: "Why not (if you like)",
                             "aria-label": `Why not ${toolName(c.tool)}`, hidden: "" });
    allow.addEventListener("change", () => { choice[c.id] = true; why.hidden = true; });
    refuse.addEventListener("change", () => { choice[c.id] = why.value.trim() || false; why.hidden = false; });
    why.addEventListener("input", () => { choice[c.id] = why.value.trim() || false; });
    return h("div.call", {},
      h("p", { title: c.tool }, h("b", {}, toolName(c.tool))), h("p.what", {}, c.summary),
      h("div.choices", { role: "group", "aria-label": toolName(c.tool) },
        h("label", {}, allow, "Allow"), h("label", {}, refuse, "Refuse"), why));
  });
  // every call asked only because of what it read: one yes for all of them
  // and the rest of this task (Hold.for_task)
  const task = hd.for_task
    ? h("button.btn", { type: "button", title: "Allow these, and what the rest of this "
        + "task asks because of the same reading. Something new it reads asks again." },
        "Allow all for this task") : null;
  const buttons = [go, task].filter(Boolean);
  const carry = settle(card, say, buttons, async (answers, forTask) => {
    const r = await api(`/api/holds/${encodeURIComponent(hd.id)}`,
                        { answers, ...(forTask ? { for_turn: true } : {}) });
    rows.forEach((row) => row.remove());
    return [h("span.what", {}, r.text || "Done, with nothing to say."), " ",
      h("button.btn.link", { type: "button", on: () => { card.busy = false; drawWaiting(); } }, "Close")];
  });
  go.addEventListener("click", () => {
    if (hd.calls.some((c) => !(c.id in choice))) {
      say.textContent = "Choose Allow or Refuse for each one first.";
      return;
    }
    carry("Carrying on. This runs the rest of the turn and can take minutes.", choice, false);
  });
  if (task) {
    task.addEventListener("click", () =>
      carry("Carrying on. This can take minutes.", Object.fromEntries(hd.calls.map((c) => [c.id, true])), true));
  }
  card.node = h("article.ask", {},
    h("p.text", {}, `${capital(hd.agent)} stopped to ask you`),
    h("p.meta", {}, "Nobody answered in time. Held ", when(hd.held_at)),
    ...rows, h("div.ops", {}, buttons), say);
  return card;
}

async function drawWaiting() {
  const data = await api("/api/waiting");
  // why an answer can't be given from here, unless it is that the door is
  // shut, which the line at the top says
  const cant = !data.door.reachable && door.serving;
  $("no-answers").hidden = !cant;
  if (cant) $("no-answers").textContent = `Questions can't be answered from here: ${sentence(data.door.why)}`;
  const now = new Map([...data.asks.map((a) => [`a${a.id}`, () => askCard(a)]),
                       ...data.holds.map((x) => [`h${x.id}`, () => holdCard(x)])]);
  for (const [id, card] of cards) if (!now.has(id) && !card.busy) cards.delete(id);
  for (const [id, make] of now) if (!cards.has(id)) cards.set(id, make());
  const nodes = [...cards.values()].map((c) => c.node), box = $("asks");
  if (nodes.length !== box.children.length || nodes.some((n, i) => box.children[i] !== n)) put(box, nodes);
  $("waiting").hidden = !nodes.length;
}

/* -- people -------------------------------------------------------------------------- */

const RUNGS = { read_only: ["Only reads", 1], ask: ["Asks before a change", 2],
                yolo: ["Changes things without asking", 3] };
const rungName = (r) => (RUNGS[r] || [r])[0];

// How a turn ended, when that is worth a word. A look back is Dvara's own
// (at /new, or after a quiet while), and "new" is an old ledger's: neither failed.
const ENDED = { end_turn: ["", ""], looked_back: ["", "Looked back for things to remember"],
                new: ["", "Started over"], cancelled: ["", "Interrupted"],
                held: ["held", "Waits for an answer"], refused: ["bad", "Turned away"],
                error: ["bad", "Failed"], over_budget: ["bad", "Out of money"],
                max_iterations: ["bad", "Stopped before it finished"] };
const ended = (r) => ENDED[r.stop_reason] || ["bad", capital(String(r.stop_reason).replace(/_/g, " "))];

function personRow(p, runs) {
  const today = p.today, limit = p.allowance.per_day;
  const has = limit !== null && limit !== undefined;
  const used = has ? (limit > 0 ? Math.min(1, today.spent / limit) : 1) : 0;
  const fill = h("span.spent" + (used >= 1 ? ".full" : ""), { "aria-hidden": "true" });
  fill.style.width = `${Math.round(used * 100)}%`;    // set here: the policy allows no style=""
  const mine = runs.filter((r) => r.actor === p.id).slice(0, 24).reverse();    // newest last
  const kinds = mine.map((r) => ended(r)[0]), count = (k) => kinds.filter((x) => x === k).length;
  return h("div.item", {}, has ? fill : null,
    h("div", {}, h("div.name", {}, p.id, p.owner ? h("span.you", {}, "you") : null),
      h("p", {}, p.permissions ? `${rungName(p.permissions)}.` : null),
      h("p.meta", {}, p.agents === null ? "Every agent" : p.agents.length ? `With ${and(p.agents)}` : "No agents",
        p.channels.length ? `, on ${and(p.channels.map(capital))}` : ", with no way to reach them"),
      p.accounts ? h("p.meta", {}, p.accounts === "own folder" ? "Accounts of their own" : "The house's shared accounts") : null),
    h("div.right", {},
      mine.length ? h("div.marks", { role: "img", "aria-label": `The last ${many(mine.length, "turn")}: ${count("")} answered, `
          + `${count("held")} waiting for an answer, ${count("bad")} failed or turned away` },
        mine.map((r, i) => h(`span.mark.${kinds[i]}`, {
          title: `${capital(r.agent)}, ${ago(r.started_at)}${ended(r)[1] ? `. ${ended(r)[1]}` : ""}` }))) : null,
      h("p", {}, has ? h("b", {}, `${usd(today.spent)} of ${usd(limit)} today`) : h("b", {}, `${usd(today.spent)} today`),
        has ? `, ${usd(today.left)} left` : ", no daily limit",
        p.allowance.per_turn != null ? `, at most ${usd(p.allowance.per_turn)} a turn` : ""),
      h("p.meta", {}, `Today: ${turns(today.turns, today.unpriced)}. `
        + `Seven days: ${turns(p.week.turns, p.week.unpriced)}, ${usd(p.week.spent)}.`),
      mine.length ? h("button.btn.link", { type: "button", "data-key": `did ${p.id}`, on: () => {
        $("who").value = p.id; $("which").value = ""; $("came").value = "";
        show("turns");
      } }, `What ${p.owner ? "you" : p.id} did`) : null));
}

function drawPeople(people, agents, runs) {
  choices("who", people.map((p) => [p.id, p.id]), "Everyone");
  choices("which", agents.map((a) => [a.name, a.name]), "Any");
  if (!changed("people", people, agents, runs.map((r) => [r.id, r.stop_reason]))) return;
  put($("all-people"), people.length ? people.map((p) => personRow(p, runs))
    : [h("p.empty", {}, "Nobody yet. Add someone in Sarathi, under Settings, People.")]);
  $("legend").hidden = !runs.length;
  $("all-agents").replaceChildren(agents.length
    ? h("dl.few", {}, agents.flatMap((a) => [h("dt", {}, a.name),
        h("dd", {}, a.people.length === people.length && people.length > 1 ? "For everyone"
          : a.people.length ? `For ${and(a.people)}` : "Nobody may use it")]))
    : h("p.empty", {}, "No agents in the door's folder."));
}

function choices(id, values, all) {
  if (!changed(`choices ${id}`, values)) return;
  const sel = $(id), was = sel.value;
  sel.replaceChildren(h("option", { value: "" }, all), ...values.map(([v, words]) => h("option", { value: v }, words)));
  sel.value = values.some(([v]) => v === was) ? was : "";
}

/* -- what they did --------------------------------------------------------------------- */

// the way each turn came in (runs.py came_by); a bridge's own word shows as it is
const CAME = { telegram: "Telegram", web: "Web", samay: "Samay", cli: "CLI", http: "HTTP" };
const PAGE = 40;
let most = PAGE;
const rows = new Map();        // run id -> { sig, node }: an opened one stays open

function toolsView(tools) {
  const groups = [];
  for (const t of tools) {
    const kind = t.refusal ? (t.refusal === "held" ? "held" : "refused") : "";
    const before = groups.at(-1);
    if (before && before.name === t.name && before.kind === kind) before.n += 1;
    else groups.push({ name: t.name, kind, n: 1, why: t.refusal });
  }
  return h("ul.tools", { "aria-label": "Tools it used, in order" }, groups.map((g) => h(`li.${g.kind}`,
    { title: g.name + (g.kind === "refused" ? `, refused: ${g.why}` : "") }, h("i", { "aria-hidden": "true" }),
    toolName(g.name), g.n > 1 ? `, ${g.n} times` : "",
    g.kind === "refused" ? h("span.bad-word", {}, " refused") : g.kind === "held" ? h("span.wait-word", {}, " waits") : null)));
}

function turnRow(r) {
  const [kind, words] = ended(r);
  const mine = r.message !== null && r.message !== undefined;
  const inside = h("div.inside", { hidden: "" });
  const open = h("button.btn.link", { type: "button", "aria-expanded": "false" }, "Step by step");
  const row = h("article.item", {},
    h("div", {}, h("div.name", {}, r.actor),
      h("p", {}, `With ${r.agent}`),
      h("p.meta", {}, when(r.started_at), r.came_by ? `, by ${CAME[r.came_by] || r.came_by}` : "",
        r.unattended && r.came_by !== "samay" ? ", on a schedule" : "",
        r.cost_usd === null ? "" : `, ${usd(r.cost_usd)}`),
      words ? h("p", {}, h(`span${kind === "bad" ? ".bad-word" : kind === "held" ? ".wait-word" : ".meta"}`, {}, words)) : null),
    h("div", {}, r.tools.length ? toolsView(r.tools) : null,
      // a scheduled turn's message is the schedule's prompt: nobody typed it
      mine ? [h("p.asked", { title: r.unattended ? "What the schedule asks" : null }, r.message),
              r.reply ? h("p.reply", {}, r.reply) : null] : null,
      mine && kind === "bad" && r.detail ? h("p.err", {}, r.detail) : null,
      open),
    inside);
  open.addEventListener("click", async () => {
    const opening = inside.hidden;
    inside.hidden = !opening;
    row.classList.toggle("open", opening);
    open.setAttribute("aria-expanded", String(opening));
    open.textContent = opening ? "Close" : "Step by step";
    if (!opening) return;
    if (!inside.childElementCount) inside.replaceChildren(h("p.meta", {}, "Looking…"));
    try {
      inside.replaceChildren(...stepsView(await api(`/api/runs/${encodeURIComponent(r.id)}/steps`), r));
    } catch (err) {
      inside.replaceChildren(h("p.meta", {}, `No steps to show: ${sentence(err.message)}`));
    }
  });
  return row;
}

// -- a run, step by step (runsteps.py): anybody else's comes as its shape
//    only, tools, times and who said yes

const secs = (n) => (n === null || n === undefined ? ""
  : n < 1 ? "under a second" : n < 90 ? `${n.toFixed(n < 10 ? 1 : 0)} s` : `${Math.round(n / 60)} min`);

const thoughtWords = (m) => {
  if (!m || m.thought == null) return "";
  const t = [m.read ? `${m.read.toLocaleString()} tokens read` : "",
             m.wrote ? `${m.wrote.toLocaleString()} written` : ""].filter(Boolean);
  return `Thought for ${secs(m.thought)}` + (t.length ? ` (${t.join(", ")})` : "");
};

function stepsView(v, r) {
  const out = [h("p.meta", {}, [v.seconds !== null && v.seconds !== undefined ? `Took ${secs(v.seconds)}` : "",
    v.model_calls && v.thinking != null ? `the model ${secs(v.thinking)} of it, over ${many(v.model_calls, "call")}` : "",
    v.outcome || ""].filter(Boolean).join(", "))];
  for (const s of v.steps) {
    const meta = [s.at ? `At ${new Date(s.at).toLocaleTimeString()}` : "", thoughtWords(s),
      s.answered_by ? `Asked ${s.answered_by}, who took ${secs(s.waited)}` : "",
      s.ran !== null && s.ran !== undefined ? `Ran for ${secs(s.ran)}` : "",
      s.pictured ? many(s.pictured, "picture") : ""].filter(Boolean).join(". ");
    out.push(h("div.step", {},
      h("b", { title: s.tool }, toolName(s.tool)),
      s.refused ? h("span.bad-word", {}, ` refused (${s.refused})`) : s.error ? h("span.bad-word", {}, " failed") : null,
      meta ? h("div.meta", {}, `${meta}.`) : null,
      s.arguments && Object.keys(s.arguments).length ? h("pre", {}, JSON.stringify(s.arguments, null, 2)) : null,
      s.result ? h("pre", {}, s.result) : null,
      ...(s.pictures || []).map((p) => /^[A-Za-z0-9+/=]+$/.test(p.data) && /^image\/[a-z]+$/.test(p.media_type)
        ? h("img", { src: `data:${p.media_type};base64,${p.data}`, alt: `what ${toolName(s.tool)} saw` }) : null)));
  }
  if (!v.steps.length) out.push(h("p", {}, "No tools: it answered from what it knew."));
  if (thoughtWords(v.answer_model)) {
    out.push(h("div.step", {}, h("b", {}, "The answer"), h("div.meta", {}, `${thoughtWords(v.answer_model)}.`)));
  }
  if (v.words === false) {
    out.push(h("p.meta", {}, "What the tools were given and read stays theirs."));
    return out;
  }
  const save = h("button.btn", { type: "button",
    title: "This turn as a Markdown file. It holds what the tools were given and read." }, "Save for a bug report");
  const say = h("span.err", { role: "status" });
  save.addEventListener("click", async () => {
    try {
      const got = await api(`/api/runs/${encodeURIComponent(r.id)}/steps?markdown=1`);
      const url = URL.createObjectURL(new Blob([got.markdown], { type: "text/markdown" }));
      h("a", { href: url, download: got.name }).click();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
      say.textContent = "";
    } catch (err) { say.textContent = `Couldn't make it: ${err.message}`; }
  });
  out.push(h("div.ops", {}, save, say));
  return out;
}

async function drawTurns() {
  const q = new URLSearchParams({ limit: String(most + 1) });
  for (const [id, name] of [["who", "actor"], ["which", "agent"], ["came", "came_by"]]) {
    if ($(id).value) q.set(name, $(id).value);
  }
  const { runs } = await api(`/api/runs?${q}`);
  const shown = runs.slice(0, most), filtered = q.size > 1;
  const nodes = shown.map((r) => {
    const sig = JSON.stringify(r);
    if (rows.get(r.id)?.sig !== sig) rows.set(r.id, { sig, node: turnRow(r) });
    return rows.get(r.id).node;
  });
  const now = new Set(shown.map((r) => r.id));
  for (const id of rows.keys()) if (!now.has(id)) rows.delete(id);
  $("older").hidden = runs.length <= most || most >= 499;
  const box = $("all-turns");
  if (!nodes.length) {
    box.replaceChildren(h("p.empty", {}, filtered ? "No turns by that choice." : "No turns yet."));
  } else if (nodes.length !== box.children.length || nodes.some((n, i) => box.children[i] !== n)) {
    put(box, nodes);
  }
}

/* -- who may do what --------------------------------------------------------------------- */

const VERDICT = { allow: "Always allow", deny: "Never allow", ask: "Always ask before" };
const THEN = { agent: "asks an agent", routine: "runs a routine", "a line to you": "tells you" };

function ruleRow(r) {
  const args = Object.entries(r.args || {}).map(([k, v]) => `${k.replace(/_/g, " ")} is ${v.join(" or ")}`);
  return h("div.item", {},
    h("div", {}, h("p", { title: r.tool }, h("b", {}, `${VERDICT[r.verdict] || capital(r.verdict)} ${toolName(r.tool)}`)),
      args.length ? h("p.meta", {}, `When ${and(args)}`) : null),
    h("div", {}, h("p", {}, r.settled ? [`Used ${r.settled === 1 ? "once" : `${r.settled} times`}, last `, when(r.last)] : "Not used"),
      r.until ? h("p.meta", {}, r.state === "ended" ? `Ended on ${r.until}` : `Until ${r.until}`) : null));
}

function rungsView(agents) {
  const by = new Map();
  for (const a of agents) by.set(a.rung, [...(by.get(a.rung) || []), a.agent]);
  return [...by].map(([rung, names]) => {
    const n = (RUNGS[rung] || [rung, 2])[1];
    return h("div.rung", {},
      h(`div.rungs${n === 3 ? ".far" : ""}`, { "aria-hidden": "true" }, [1, 2, 3].map((i) => h(`i${i <= n ? ".on" : ""}`))),
      h("p", {}, h("b", {}, rungName(rung)), by.size > 1 || names.length < 4 ? `: ${and(names)}` : `: all ${names.length} agents`));
  });
}

function allowedRow(p, days) {
  const d = p.did;
  const how = [[d.asked, "after asking"], [d.rule, "by a rule"], [d.ahead, "granted to a schedule ahead"],
               [d.for_turn, "by a yes for the whole task"]].filter(([n]) => n).map(([n, w]) => `${n} ${w}`);
  return h("div.item", {},
    h("div", {}, h("div.name", {}, p.id, p.owner ? h("span.you", {}, "you") : null),
      p.approver ? h("p.meta", {}, `Asks ${p.approver} first`) : null,
      p.trusted.length ? h("p.meta", {}, `Trusts ${and(p.trusted)}`) : null,
      p.phones.length ? h("p.meta", {}, `Phones: ${and(p.phones)}`) : null),
    h("div", {}, p.agents.length ? rungsView(p.agents) : h("p.meta", {}, "No agents"),
      h("p.meta", {}, d.ran || d.refused
        ? `In ${days} days: ${many(d.ran, "call")} ran${d.by_program ? `, ${d.by_program} with nobody watching` : ""}`
          + `${how.length ? `, ${and(how)}` : ""}. ${d.refused ? `${d.refused} refused.` : ""}`
        : `Nothing in ${days} days.`)));
}

async function drawAllowed() {
  const g = await api("/api/grants");
  $("n-look").textContent = g.look.length ? `${g.look.length} to look at` : "";
  if (!changed("allowed", g)) return;
  const part = (title, ...kids) => [h("h2.more-head", {}, title), ...kids.flat()];
  const few = (list) => h("div", {}, list);
  const program = (s, title, body) => h("div.item", {},
    h("div", {}, h("p", {}, h("b", {}, title)), h("p.meta", {}, `${s.person}${s.state && s.state !== "active" ? `, ${s.state}` : ""}`)),
    h("div", {}, body));
  const tools = (list) => and(list.map(toolName));
  $("all-allowed").replaceChildren(
    ...g.look.map((x) => h("p.note", {}, h("b", {}, sentence(x.said)), " ", // a fix that starts with a command keeps it as it is typed
      /^(samay|prahari) /.test(x.fix) ? `${x.fix}.` : sentence(x.fix.replace(/ → /g, ", ")))),
    h("p.house-rule", {}, `In this house an agent ${rungName(g.house.rung || "ask").toLowerCase()}, unless something below says more or less.`,
      g.house.assumed ? h("span.meta", {}, g.house.serving ? " (A guess until the door next starts.)"
                                                          : " (A guess: the door isn't running.)") : null),
    few(g.people.map((p) => allowedRow(p, g.days))),
    ...part("Rules", g.rules.length ? few(g.rules.map(ruleRow))
      : h("p.empty", {}, "None. You add one in Sarathi, under Settings, Rules.")),
    ...part("Schedules with tools of their own", g.asked.samay ? h("p.empty", {}, `Samay: ${sentence(g.asked.samay)}`) : [],
      g.schedules.length ? few(g.schedules.map((s) => program(s, sentence(s.sentence), h("p", {}, `May use ${tools(s.tools)}`))))
        : g.asked.samay ? [] : h("p.empty", {}, "None.")),
    ...part("Watches", g.asked.prahari ? h("p.empty", {}, `Prahari: ${sentence(g.asked.prahari)}`) : [],
      g.watches.length ? few(g.watches.map((w) => program(w, w.name, [
        h("p", {}, `${w.looks_with ? `Looks with ${toolName(w.looks_with)}` : w.senses ? `Senses ${w.senses}`
          : w.listens ? "Listens" : "Looks"}, then ${THEN[w.then] || w.then}`),
        w.then_tools.length ? h("p.meta", {}, `That turn may use ${tools(w.then_tools)}`) : null])))
        : g.asked.prahari ? [] : h("p.empty", {}, "None.")));
}

/* -- schedules and files --------------------------------------------------------------------- */

// how a schedule's last run went (Samay's store.py OUTCOMES)
const LAST = { ok: "Went well", quiet: "Went well, nothing to tell", failed: "Failed", timed_out: "Ran out of time",
               interrupted: "Was cut off", needs_person: "Needs you", held: "Waits for an answer", busy: "Was busy",
               missed: "Missed", skipped: "Skipped", running: "Running", refused: "Something was refused" };

function scheduleRow(s) {
  const bad = s.last && ["failed", "timed_out", "interrupted", "missed"].includes(s.last.outcome);
  return h("div.item", {},
    h("div", {}, h("p.asked", {}, sentence(s.sentence)),
      h("p.meta", {}, `${s.person}${s.agent ? `, with ${s.agent}` : ""}`)),
    h("div", {}, h("p", {}, s.state === "active" ? [h("b", {}, "Next "), when(s.next_at, soon)] : h("b", {}, capital(s.state))),
      s.paused_because ? h("p.err", {}, sentence(s.paused_because)) : null,
      h("p.meta", {}, s.last ? [h(bad ? "span.bad-word" : "span", {}, LAST[s.last.outcome] || capital(s.last.outcome || "Ran")),
        " ", s.last.at ? when(s.last.at) : ""] : "Not run yet"),
      s.prompt !== null && s.prompt !== undefined ? h("p.reply", { title: s.prompt }, s.prompt) : null));
}

async function drawSchedules() {
  const data = await api("/api/schedules");
  if (!changed("schedules", data)) return;
  // the house's menu leads to Samay's page signed in; its plain address doesn't
  const menu = document.querySelector('.rail a[href$="#open=samay"]');
  const to = menu?.href || data.samay.page;
  $("all-schedules").replaceChildren(
    h("p.about", {}, "What a schedule asks shows only for your own. ", to
      ? [h("a", menu ? { href: to } : { href: to, target: "_blank", rel: "noopener noreferrer" }, "Change them in Schedules"), "."]
      : null),
    data.schedules.length ? h("div", {}, data.schedules.map(scheduleRow))
      : h("p.empty", {}, data.samay.found ? "Nobody here has a schedule." : sentence(data.samay.why)));
}

const FEW = 6;
const whole = new Set();       // folders shown in full
let reading = null;            // { folder, node }: the file that is open

async function drawFiles() {
  const { folders } = await api("/api/files");
  lastFolders = folders;
  layFiles();
}
let lastFolders = [];

function layFiles() {
  if (!changed("files", lastFolders, [...whole], reading?.n)) return;
  const shown = lastFolders.filter((f) => f.count);
  put($("all-files"), shown.length ? shown.map(folderRow) : [h("p.empty", {}, "No files yet.")]);
}

function folderRow(f) {
  const id = `${f.person}/${f.agent}`;
  const files = whole.has(id) ? f.files : f.files.slice(0, FEW);
  return h("div.item", {},
    h("div", {}, h("div.name", {}, f.person, f.owner ? h("span.you", {}, "you") : null),
      h("p", {}, `With ${f.agent}`), h("p.meta", {}, `${many(f.count, "file")}, ${size(f.bytes)}`)),
    h("div", {},
      h("ul.file-list", {}, files.map((file) => h("li", {},
        f.owner ? h("button", { type: "button", "data-key": `${id}/${file.path}`, on: () => openFile(id, f.agent, file.path) }, file.path)
                : h("span", {}, file.path),
        h("span.meta", {}, `${size(file.size)}, `, when(file.modified))))),
      f.files.length > FEW ? h("button.btn.link", { type: "button", "data-key": `all ${id}`, on: () => {
        if (!whole.delete(id)) whole.add(id);
        layFiles();
      } }, whole.has(id) ? "Show fewer" : `Show all ${f.files.length}`) : null,
      whole.has(id) && f.count > f.files.length ? h("p.meta", {}, `The newest ${f.files.length} of ${f.count}.`) : null),
    reading?.folder === id ? reading.node : null);
}

let opened = 0;
async function openFile(folder, agent, path) {
  const n = opened += 1;
  const close = h("button.btn", { type: "button", on: () => { reading = null; layFiles(); } }, "Close");
  const node = h("div.inside", {}, h("p", {}, h("b", {}, path)), h("p.meta", {}, "Opening…"));
  reading = { folder, node, n };
  layFiles();
  let body;
  try {
    const f = await api(`/api/file?agent=${encodeURIComponent(agent)}&path=${encodeURIComponent(path)}`);
    body = f.binary ? [h("p", {}, "This isn't text, so it isn't shown here. To get it, send ",
                         h("code", {}, `/file ${path}`), " in your chat.")]
      : [f.truncated ? h("p.meta", {}, "The first 256 KB.") : null, h("pre", {}, f.text)];
  } catch (err) {
    body = [h("p.err", {}, `Couldn't open it: ${err.message}`)];
  }
  node.replaceChildren(h("p", {}, h("b", {}, path)), ...body.filter(Boolean), h("div.ops", {}, close));
  node.scrollIntoView({ block: "nearest" });
}

/* -- the views, each at its own address so a reload stays put; no element has a
   view's name as its id, or the browser would scroll to it ----------------------- */

const VIEWS = { people: null, turns: drawTurns, allowed: drawAllowed, schedules: drawSchedules, files: drawFiles };
const viewNow = () => document.body.dataset.view;
function show(view) {
  history.replaceState(null, "", view === "people" ? location.pathname : `#${view}`);
  showView();
}
function showView() {
  const asked = location.hash.slice(1);
  document.body.dataset.view = asked in VIEWS ? asked : "people";
  for (const b of document.querySelectorAll(".tabs button")) {
    b.setAttribute("aria-selected", String(b.dataset.view === viewNow()));
    if (b.dataset.view === viewNow()) b.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  if (token && VIEWS[viewNow()]) attempt(VIEWS[viewNow()]);
}

function wrong(err) {
  if (err instanceof Unauthorized) {
    $("gate").hidden = false;
    $("main").hidden = true;
    $("state-line").textContent = "";
    return;
  }
  $("problem").hidden = !err;
  if (err) $("problem").textContent = `Dvara's page couldn't read that: ${sentence(err.message)}`;
}
async function attempt(what) {
  try { await what(); wrong(null); } catch (err) { wrong(err); }
}

// What every view needs, and the one that is open: Samay, Prahari and the
// folders are asked only while somebody looks at them.
async function refresh() {
  if (!token) return wrong(new Unauthorized());
  await attempt(async () => {
    const [st, people, agents, recent] = await Promise.all([
      api("/api/status"), api("/api/people"), api("/api/agents"), api("/api/runs?limit=120")]);
    $("gate").hidden = true;
    $("main").hidden = false;
    drawStatus(st);
    drawPeople(people.people, agents.agents, recent.runs);
    await drawWaiting();
    if (VIEWS[viewNow()]) await VIEWS[viewNow()]();
    for (const t of document.querySelectorAll("time[data-at]")) {
      t.textContent = (t.dataset.words ? soon : ago)(t.dataset.at);
    }
  });
}

choices("came", Object.entries(CAME), "Any way");
for (const id of ["who", "which", "came"]) {
  $(id).addEventListener("change", () => { most = PAGE; attempt(drawTurns); });
}
$("older").addEventListener("click", () => { most = Math.min(499, most + PAGE); attempt(drawTurns); });
for (const b of document.querySelectorAll(".tabs button")) b.addEventListener("click", () => show(b.dataset.view));
window.addEventListener("hashchange", showView);
showView();
// the count beside "Who may do what" is worth knowing before it is opened
refresh().then(() => { if (token && !$("main").hidden) drawAllowed().catch(() => {}); });
setInterval(() => { if (!document.hidden) refresh(); }, EVERY);
// a question gives up after two minutes (by default): look more often
setInterval(() => { if (!document.hidden && token) drawWaiting().catch(() => {}); }, 5000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
