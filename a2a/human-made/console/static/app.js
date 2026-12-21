// Copyright (c) 2026 IndyKite
// The page of the human-made console. Everything it shows comes from /api/*; text from the fleet, the
// gateways and the graph is written with textContent, never as markup.

const $ = (selector) => document.querySelector(selector);
const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

const state = { me: null, config: null, graph: null, track: null, action: "check", busy: false, last: null };

// The workflow each action runs in: its paths are drawn before the request is sent.
const WORKFLOW = { check: "wf-check", ingest: "wf-ingest", open: "wf-library", list: "wf-library", sign: "wf-sign" };
const HEADLINES = {
  verified: ["✓", "Verified registered master", "The mark is there, the signature checks out, and the audio matches what was signed."],
  changed: ["≠", "Registered, but changed", "It came from a signed recording, but this is not that file."],
  "not-trusted": ["!", "Claim not trusted", "There is a record, but it was withdrawn and cannot be relied on."],
  "nothing-found": ["?", "Nothing found", "No mark and no known fingerprint. That is never proof of anything about the track."],
};
const GENRE_COLORS = ["#f4b860", "#7cb7ff", "#4fd1a1", "#b79bff", "#ff9d7a", "#7fe0e6", "#e7a6ff", "#c9d36b"];
const PRIVATE_LABELS = {
  isrc_demo: "ISRC (demo)",
  master_format: "Master",
  royalty_split: "Royalty split",
  rights_contact: "Rights contact",
  session_notes: "Session notes",
  licensed_to: "Licensed to",
};

async function getJSON(url, options) {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => ({}));
  return { ok: response.ok, status: response.status, body };
}

const colorOf = (genre) => {
  let sum = 0;
  for (const char of String(genre)) sum += char.charCodeAt(0);
  return GENRE_COLORS[sum % GENRE_COLORS.length];
};
const me = () => (state.me?.logged_in ? (state.graph?.people || []).find((p) => p.sub === state.me.sub) || null : null);
const track = () => (state.graph?.tracks || []).find((t) => t.id === state.track) || null;
const nameOf = (sub) => (state.graph?.people || []).find((p) => p.sub === sub)?.name || sub;

// ---------- who and tracks ----------

function renderWho() {
  const who = $("#who");
  who.replaceChildren();
  if (state.me?.logged_in) {
    who.append(el("span", "", state.me.name), Object.assign(el("a", "", "log out"), { href: state.me.logout_url || "/auth/logout" }));
  } else {
    who.append(el("span", "", "not logged in"));
  }
  const list = $("#people");
  list.replaceChildren();
  const distributors = Object.fromEntries((state.graph?.distributors || []).map((d) => [d.id, d.name]));
  for (const person of state.graph?.people || []) {
    const item = el("li", state.me?.logged_in && person.sub === state.me.sub ? "me" : "");
    const text = el("div");
    const line = el("small");
    line.append(el("span", `kind ${person.kind}`, person.kind), document.createTextNode(distributors[person.distributor] || person.role));
    text.append(el("b", "", person.name), line);
    const link = el("a", "", "log in");
    link.href = `/auth/login?hint=${encodeURIComponent(person.email)}`;
    item.append(text, link);
    list.append(item);
  }
}

function renderTracks() {
  const list = $("#tracks");
  list.replaceChildren();
  const person = me();
  for (const item of state.graph?.tracks || []) {
    const rights = Graphs.rightsOf(state.graph, item, person);
    const button = el("button", item.id === state.track ? "active" : "");
    button.type = "button";
    const tile = el("span", "tile", item.genre.slice(0, 2).toUpperCase());
    tile.style.background = colorOf(item.genre);
    const text = el("span");
    text.append(el("b", "", item.title), el("small", "", `${item.artist} · ${item.genre}`));
    const badge = rights.created ? ["yours", "yours"] : rights.licensed ? ["licensed", "licensed"] : ["public", "public"];
    button.append(tile, text, el("span", `badge ${badge[0]}`, badge[1]));
    button.addEventListener("click", () => selectTrack(item.id));
    const row = el("li");
    row.append(button);
    list.append(row);
  }
  $("#tracksHint").textContent = person
    ? "The badge says what the graph gives you on each recording."
    : "Twelve recordings. Log in to see what the graph gives you on each.";
}

function renderHero() {
  const item = track();
  const cover = $("#cover");
  cover.replaceChildren();
  if (!item) return;
  cover.style.background = `linear-gradient(135deg, ${colorOf(item.genre)}, #1a2230)`;
  [34, 70, 100, 58, 84, 40, 66].forEach((height) => {
    const bar = el("i");
    bar.style.height = `${height}%`;
    cover.append(bar);
  });
  $("#heroKicker").textContent = `${item.genre} · ${item.id}`;
  $("#heroTitle").textContent = item.title;
  $("#heroByline").textContent = `${item.artist} · in this demo, signed by ${nameOf(item.creator)}`;
  const ready = Boolean(state.me?.logged_in) && !state.busy;
  document.querySelectorAll("#actions button").forEach((button) => {
    button.disabled = !ready;
    button.classList.toggle("active", button.dataset.action === state.action && Boolean(state.last));
  });
  $("#askForm button").disabled = !ready;
  $("#prompt").placeholder = (state.config?.prompts?.[state.action] || "").replace("{track}", item.id);
}

function selectTrack(id) {
  if (state.busy) return;
  state.track = id;
  state.last = null;
  renderTracks();
  renderHero();
  renderGraphs();
  clearResults();
}

function clearResults() {
  $("#banner").className = "banner idle";
  $("#headline").textContent = state.me?.logged_in ? "Ask something about this track." : "Log in, pick a track, and ask.";
  $("#reply").textContent = "";
  $("#verifyBody").className = "empty";
  $("#verifyBody").textContent = "Check the file to see what the registry knows about it.";
  $("#trackBody").className = "empty";
  $("#trackBody").textContent = "Open the track to listen to it and see its metadata.";
  $("#intentBody").className = "empty";
  $("#intentBody").textContent = "Ask something to see how your words were read.";
  $("#hops").replaceChildren();
}

// ---------- the graphs ----------

function renderGraphs() {
  const item = track();
  if (!item || !state.graph) return;
  const person = me();
  const rights = Graphs.provenance($("#provenanceGraph"), { graph: state.graph, track: item, me: person });
  const list = $("#rights");
  list.replaceChildren();
  for (const right of rights.list) {
    const row = el("li", right.ok ? "yes" : "no");
    const text = el("span", "", right.name);
    text.append(el("small", "", right.why));
    row.append(text);
    list.append(row);
  }
  $("#provenanceCaption").textContent = person
    ? `What the graph says about ${item.title}, and where ${person.name.split(" ")[0]} stands in it.`
    : state.me?.logged_in
      ? `${state.me.name} is logged in but is no Person of the graph: nothing is granted.`
      : `What the graph says about ${item.title}. Log in to see where you stand in it.`;
  $("#graphSource").textContent =
    state.graph.source === "graph"
      ? "Read from the knowledge graph just now. The ticks are worked out from it; the services ask the platform themselves."
      : `Not read from the graph (${state.graph.reason || "no answer"}). Shown from the file shipped with the console.`;
  renderPath();
}

function renderPath() {
  const action = state.last?.result?.action || state.last?.request?.action || state.action;
  const workflow = (state.graph?.workflows || []).find((w) => w.id === WORKFLOW[action]);
  const paths = workflow?.paths?.length ? workflow.paths : [["front-desk"]];
  Graphs.path($("#pathGraph"), {
    paths,
    steps: state.last?.steps,
    labels: state.config?.labels || {},
    gateways: state.config?.gateways || {},
    personName: me()?.name || state.me?.name || "You",
    sent: state.last?.auth_mode !== "none",
  });
  const carried = "You send your own token; from the first gateway on, every call carries the delegated token (X-IK-Token).";
  $("#pathCaption").textContent = state.last
    ? `The workflow "${workflow?.name || action}", as it went. ${carried}`
    : `The workflow "${workflow?.name || action}". Grey until you ask. ${carried}`;
}

function renderHops(steps) {
  const list = $("#hops");
  list.replaceChildren();
  for (const step of steps) {
    const item = el("li", step.outcome);
    const body = el("div");
    const line = el("div");
    line.append(document.createTextNode(`${step.from_label} → `), el("code", "", step.gateway || "?"), document.createTextNode(` → ${step.to_label}`));
    if (step.what) line.append(document.createTextNode(` · ${step.what}`));
    body.append(line);
    let said = "admitted, answered";
    if (step.outcome === "refused") {
      said =
        step.refused_by === "service"
          ? "the gateway admitted the call; the service asked the platform and the policy said no"
          : step.refused_by === "intent"
            ? `the gateway found no intent in the words: ${step.error}`
            : `the gateway answered ${step.status}: ${step.status === 403 ? "the graph does not allow this path for you" : "no valid token"}`;
    } else if (step.outcome === "failed") {
      said = step.error || "no answer";
    }
    body.append(el("small", "", said));
    if (step.token.present) {
      const chain = el("div", "chain");
      chain.append(el("span", "person", state.last?.person?.name || "you"));
      [...step.token.chain].reverse().forEach((link) => chain.append(el("i", "", "▸"), el("span", "", link.name)));
      body.append(chain);
    }
    item.append(el("span", "n", String(step.n)), body);
    list.append(item);
  }
}

// ---------- the result cards ----------

function facts(rows) {
  const list = el("dl", "facts");
  for (const [term, value, className] of rows) {
    if (value === null || value === undefined || value === "") continue;
    list.append(el("dt", "", term), el("dd", className || "", String(value)));
  }
  return list;
}

function renderVerify(result) {
  const body = $("#verifyBody");
  body.className = "";
  body.replaceChildren();
  if (!result?.outcome) {
    body.className = "empty";
    body.textContent = result?.known === false ? "There is no such file to check." : "The check did not complete.";
    return;
  }
  const [seal, title, meaning] = HEADLINES[result.outcome];
  const head = el("div", `outcome ${result.outcome}`);
  const text = el("div");
  text.append(el("b", "", title), el("small", "", meaning));
  head.append(el("span", "seal", seal), text);
  body.append(head);
  const record = result.record;
  body.append(
    facts([
      ["Signed by", record?.signer_name],
      ["Signed on", record?.signed_at?.slice(0, 10)],
      ["Record", record?.id, "mono"],
      ["Record status", record?.status, record?.status === "valid" ? "yes" : "no"],
      ["Signature", record ? (result.signature_valid ? "valid" : "does not check out") : null, result.signature_valid ? "yes" : "no"],
      ["Audio match", record ? (result.audio_matches ? "the audio matches" : "the audio differs") : null, result.audio_matches ? "yes" : "no"],
      ["Found by", result.found_by ? `its ${result.found_by}` : "nothing to go by"],
      ["Fingerprint", `${String(result.fingerprint).slice(0, 24)}…`, "mono"],
    ]),
  );
  if ("evidence" in result) {
    body.append(el("h3", "sub", "Evidence pack"));
    if (result.evidence?.known) {
      const file = result.evidence.file;
      body.append(
        facts([
          ["File", `${file.name} · ${file.bytes.toLocaleString()} bytes`],
          ["Mark in the file", file.mark || "none", "mono"],
          ...Object.entries(result.evidence.private).map(([key, value]) => [PRIVATE_LABELS[key] || key, show(value)]),
        ]),
      );
      body.append(el("p", "hint", origin("Private metadata", result.evidence.private_source)));
    } else {
      // Two different refusals: the gateway did not admit the call, or the catalogue asked the platform and got a no.
      const stopped = (state.last?.steps || []).find((step) => step.to === "catalogue" && step.outcome !== "delivered");
      const why =
        stopped?.refused_by === "gateway"
          ? "the gateway in front of the catalogue did not admit you: verification at ingest is for distributors."
          : "this track was not licensed to your distributor.";
      body.append(el("div", "locked-player", `The evidence pack was not released to you: ${why}`));
    }
  }
  const says = el("div", "says");
  const does = el("div");
  does.append(el("b", "", "What a record says"), document.createTextNode("A verified person signed this exact recording, on this date."));
  const doesNot = el("div");
  doesNot.append(el("b", "", "What it does not say"), document.createTextNode("Who owns it, or who may release it. That is in the graph."));
  says.append(does, doesNot);
  body.append(says);
}

// Where a part of the metadata was read from; the catalogue says so for each part it read.
function origin(what, source) {
  return source === "graph"
    ? `${what} read from the Track node in the knowledge graph.`
    : `${what} read from the catalogue's own file: the graph could not be read.`;
}

function show(value) {
  if (Array.isArray(value)) return value.length ? value.join(", ") : "nobody";
  if (value && typeof value === "object") return Object.entries(value).map(([k, v]) => `${k} ${v}%`).join(" · ");
  return value;
}

function renderTrack(result) {
  const body = $("#trackBody");
  body.className = "";
  body.replaceChildren();
  if (!result?.track) {
    body.className = "empty";
    body.textContent = "The track could not be opened.";
    return;
  }
  if (result.ticket) {
    const audio = el("audio");
    audio.controls = true;
    audio.preload = "none";
    audio.src = `/api/stream/${encodeURIComponent(result.ticket)}`;
    body.append(audio);
  } else {
    body.append(el("div", "locked-player", "The catalogue gave no ticket to listen: the platform did not answer yes for this track."));
  }
  const item = result.track;
  body.append(
    facts([
      ["Title", item.title],
      ["Artist", item.artist],
      ["Album", item.album],
      ["Genre", item.genre],
      ["Duration", item.duration],
      ["Released", item.released],
      ["Licence", item.licence],
    ]),
  );
  body.append(el("p", "hint", origin("Public metadata", result.source)));
  body.append(el("h3", "sub", "Private metadata"));
  if (result.private) {
    body.append(facts(Object.entries(result.private).map(([key, value]) => [PRIVATE_LABELS[key] || key, show(value)])));
    body.append(el("p", "hint", origin("Private metadata", result.private_source)));
  } else {
    body.append(facts((result.withheld || []).map((key) => [PRIVATE_LABELS[key] || key, "not for you", "locked"])));
  }
}

function renderIntent(data) {
  const body = $("#intentBody");
  body.className = "";
  body.replaceChildren();
  body.append(el("blockquote", "", data.prompt));
  const intent = data.intent;
  if (!intent) {
    body.append(el("p", "hint", data.answer.intent_error ? `The gateway refused: ${data.answer.intent_error}` : "No record from the Intent Agent for this request: the intent check is off, or its record has not arrived."));
    return;
  }
  const list = el("ul", "evals");
  for (const evaluation of intent.evaluations) {
    const row = el("li");
    const resource = evaluation.resource || {};
    row.append(
      el("code", "", `${evaluation.subject?.type || "Person"}`),
      el("code", "action", evaluation.action?.name || "any action"),
      el("code", "", `${resource.type || "?"}${resource.id ? ` ${resource.id}` : ""}`),
    );
    list.append(row);
  }
  if (!intent.evaluations.length) body.append(el("p", "hint", intent.reason || `No intent was found (${intent.outcome}).`));
  body.append(list);
}

// ---------- audit ----------

const seen = new Set();

function recordItem(entry, fresh) {
  const record = entry.record || {};
  const item = el("li", `rec${fresh ? " fresh" : ""}`);
  item.append(el("time", "", (entry.received_at || "").slice(11, 23)));
  const kind = entry.source === "token-service" ? " ts" : entry.source === "intent-agent" ? " ia" : "";
  item.append(el("span", `svc${kind}`, String(record.service || entry.source || "")));
  const what = el("span");
  const decision = String(record.decision || record.outcome || "");
  what.append(el("b", /NOT_|DENIED|ERROR|REFUSED|INVALID|FAILED/i.test(decision) ? "no" : "yes", decision || "record"));
  const parts = [record.action, record.reason, record.prompt && `"${record.prompt}"`, record.subject && `subject ${record.subject}`];
  what.append(document.createTextNode(parts.filter(Boolean).join(" · ")));
  item.append(what);
  const details = el("details");
  details.append(el("summary", "", "record"), el("pre", "", JSON.stringify(record, null, 2)));
  item.append(details);
  return item;
}

function addRecords(entries, fresh) {
  const ledger = $("#ledger");
  for (const entry of entries) {
    if (seen.has(entry.seq)) continue;
    seen.add(entry.seq);
    ledger.querySelector(".empty")?.remove();
    ledger.prepend(recordItem(entry, fresh));
  }
}

// ---------- asking ----------

function verdict(data) {
  if (data.answer.intent_error) return ["warn", "The gateway could not tell what you are asking for.", data.answer.intent_error];
  const refused = data.steps.find((step) => step.outcome !== "delivered");
  if (!data.result && refused) {
    const status = refused.status === 403 ? "The graph does not let you start this workflow." : `${refused.gateway} answered ${refused.status || "nothing"}.`;
    return ["bad", status, refused.error];
  }
  const outcome = data.result?.outcome;
  const tone = refused ? "warn" : outcome === "not-trusted" ? "bad" : outcome === "changed" ? "warn" : outcome === "nothing-found" ? "idle" : "good";
  return [tone, data.answer.reply || "Done.", ""];
}

async function ask(action, prompt) {
  if (state.busy || !state.me?.logged_in || !state.track) return;
  state.busy = true;
  state.action = action === "auto" ? state.action : action;
  renderHero();
  const banner = $("#banner");
  banner.className = "banner busy";
  $("#headline").textContent = "Asking";
  $("#reply").textContent = "";
  document.querySelectorAll("#ledger .fresh").forEach((node) => node.classList.remove("fresh"));
  try {
    const { ok, status, body } = await getJSON("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, track: state.track, prompt: prompt || "" }),
    });
    if (!ok) {
      banner.className = "banner bad";
      $("#headline").textContent = status === 401 ? "Your login expired: log in again." : `The console answered ${status}.`;
      if (status === 401) await loadMe();
      return;
    }
    state.last = body;
    state.action = body.result?.action || state.action;
    const [tone, headline, detail] = verdict(body);
    banner.className = `banner ${tone}`;
    $("#headline").textContent = headline;
    $("#reply").textContent = detail;
    const kind = body.result?.action;
    if (kind === "check" || kind === "ingest") renderVerify(body.result);
    if (kind === "open") renderTrack(body.result);
    renderIntent(body);
    renderHops(body.steps);
    renderPath();
    addRecords(body.records || [], true);
  } catch {
    banner.className = "banner bad";
    $("#headline").textContent = "The console could not be reached. Try again.";
  } finally {
    state.busy = false;
    renderHero();
  }
}

// ---------- start ----------

async function loadMe() {
  const { body } = await getJSON("/api/me");
  state.me = body;
}

async function loadGraph() {
  const { body } = await getJSON("/api/graph").catch(() => ({ body: null }));
  if (!body?.tracks) return false;
  const changed = JSON.stringify(body) !== JSON.stringify(state.graph);
  state.graph = body;
  return changed;
}

async function loadHealth() {
  const { body } = await getJSON("/api/health").catch(() => ({ body: {} }));
  document.querySelectorAll("#health li").forEach((item) => {
    const up = Boolean(body[item.dataset.key]);
    item.className = up ? "up" : "down";
    item.setAttribute("aria-label", `${item.textContent}: ${up ? "up" : "down"}`);
  });
}

async function start() {
  const [config] = await Promise.all([getJSON("/api/config"), loadMe(), loadGraph()]);
  state.config = config.body;
  state.track = state.graph?.tracks?.[0]?.id || null;
  renderWho();
  renderTracks();
  renderHero();
  renderGraphs();
  clearResults();
  const error = new URLSearchParams(location.search).get("login_error");
  if (error) {
    $("#banner").className = "banner bad";
    $("#headline").textContent = `Login failed: ${error}`;
  }
  document.querySelectorAll("#actions button").forEach((button) => button.addEventListener("click", () => ask(button.dataset.action, "")));
  $("#askForm").addEventListener("submit", (event) => {
    event.preventDefault();
    const words = $("#prompt").value.trim();
    if (words) ask("auto", words);
  });
  const recent = await getJSON("/api/audit/recent?limit=30");
  addRecords(recent.body.entries || [], false);
  new EventSource("/api/audit/stream").addEventListener("audit", (event) => addRecords([JSON.parse(event.data)], true));
  loadHealth();
  setInterval(loadHealth, 15000);
  let refreshing = false;
  setInterval(async () => {
    if (state.busy || refreshing) return;
    refreshing = true;
    try {
      if ((await loadGraph()) && !state.busy) {
        renderWho();
        renderTracks();
        renderGraphs();
      }
    } finally {
      refreshing = false;
    }
  }, 15000);
}

start();
