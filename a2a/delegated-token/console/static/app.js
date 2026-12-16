// Copyright (c) 2026 IndyKite
// The page of the delegated-token console. Everything it shows comes from /api/*; text from the
// fleet and the gateways is written with textContent, never as markup.

const $ = (selector) => document.querySelector(selector);
const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

const SCENES = [
  { id: "two", tone: "good", title: "Two hops", note: "Concierge → tracking MCP server", route: "track", plain: [], auth: "delegation" },
  { id: "three", tone: "good", title: "Three hops", note: "Concierge → Customs Agent → tracking", route: "customs", plain: [], auth: "delegation" },
  { id: "plain", tone: "bad", title: "Without the package", note: "The next gateway answers 401", route: "track", plain: ["concierge"], auth: "delegation" },
  { id: "second", tone: "bad", title: "Broken at the second hop", note: "Customs Agent drops the token", route: "customs", plain: ["customs"], auth: "delegation" },
  { id: "partner", tone: "good", title: "A service outside the gateways", note: "The package keeps the token", route: "rates", plain: [], auth: "delegation" },
  { id: "leak", tone: "bad", title: "The leak the package prevents", note: "A hand-set header, a plain client", route: "rates", plain: ["concierge"], auth: "delegation" },
  { id: "policy", tone: "warn", title: "Token arrives, policy says no", note: "Customs route as Percival: 403", route: "customs", plain: [], auth: "delegation", person: "percival@contextsworth.com" },
  { id: "door", tone: "bad", title: "No token at the door", note: "The entry gateway answers 401", route: "track", plain: [], auth: "none" },
];

// Each line is a list of [text, marked] segments.
const CODE = {
  track: {
    hint: "Route track: the Freight Concierge calls a tool of the tracking MCP server through iag-tracking.",
    with: [
      [["from indykite_delegated_token.client.httpx2 import http_client", true]],
      [[""]],
      [["async with ("]],
      [["    "], ["http_client()", true], [" as client,"]],
      [["    streamable_http_client(TRACKING_MCP_URL, http_client=client) as (read, write),"]],
      [["    ClientSession(read, write) as session,"]],
      [["):"]],
      [["    await session.initialize()"]],
      [['    result = await session.call_tool("shipment_status", {"shipment": shipment})']],
    ],
    without: [
      [["import httpx2"]],
      [[""]],
      [["async with ("]],
      [["    "], ["httpx2.AsyncClient()", true], [" as client,"]],
      [["    streamable_http_client(TRACKING_MCP_URL, http_client=client) as (read, write),"]],
      [["    ClientSession(read, write) as session,"]],
      [["):"]],
      [["    await session.initialize()   "], ["# 401 at iag-tracking", true]],
    ],
  },
  customs: {
    hint: "Route customs: the Freight Concierge asks the Customs Agent through iag-customs, which then calls the tracking MCP server.",
    with: [
      [["from indykite_delegated_token.client.a2a import DelegatedTokenInterceptor", true]],
      [[""]],
      [["card = await A2ACardResolver(http, CUSTOMS_AGENT_URL).get_agent_card()"]],
      [["client = ClientFactory(config).create("]],
      [["    card, "], ["interceptors=[DelegatedTokenInterceptor()]", true], [","]],
      [[")"]],
      [["async for response in client.send_message(request):"]],
      [["    ..."]],
    ],
    without: [
      [["card = await A2ACardResolver(http, CUSTOMS_AGENT_URL).get_agent_card()"]],
      [["client = ClientFactory(config).create("]],
      [["    card, "], ["interceptors=[]", true], [","]],
      [[")"]],
      [["async for response in client.send_message(request):   "], ["# 401 at iag-customs", true]],
      [["    ..."]],
    ],
  },
  rates: {
    hint: "Route rates: the Freight Concierge calls a partner that no gateway protects. The header is set by hand on purpose.",
    with: [
      [["from indykite_delegated_token.client.httpx2 import http_client", true]],
      [[""]],
      [['headers = {"X-IK-Token": get_delegated_token()}   # a mistake']],
      [["async with "], ["http_client()", true], [" as client:"]],
      [["    # the partner announces nothing: the package removes the header"]],
      [["    response = await client.get(PARTNER_URL, headers=headers)"]],
    ],
    without: [
      [["import httpx2"]],
      [[""]],
      [['headers = {"X-IK-Token": get_delegated_token()}   # a mistake']],
      [["async with "], ["httpx2.AsyncClient()", true], [" as client:"]],
      [["    "], ["# the partner now holds a token that acts for the person", true]],
      [["    response = await client.get(PARTNER_URL, headers=headers)"]],
    ],
  },
};

const state = { me: null, config: null, graph: null, busy: false, scene: null, result: null };
// The scene waiting for another person to log in: the login reloads the page, so it is kept for the tab.
const PENDING_SCENE = "delegated-token-pending-scene";

async function getJSON(url, options) {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => ({}));
  return { ok: response.ok, status: response.status, body };
}

// ---------- who ----------

// Whether a person of the graph is the logged-in account. A Person node is matched by its subject, as the
// gateways resolve it: the same email on another subject is another person. The shipped file has no
// subjects, so its people are matched by email.
function isMe(person) {
  if (!state.me?.logged_in) return false;
  return person.sub ? person.sub === state.me.sub : Boolean(person.email) && person.email === state.me.email;
}

// What the line under the Send button says: why it is disabled, or which login a chosen scene waits for.
function runHint() {
  if (!state.me?.logged_in && !sessionStorage.getItem(PENDING_SCENE)) return "Log in as one of the people first.";
  const pending = SCENES.find((scene) => scene.id === sessionStorage.getItem(PENDING_SCENE));
  if (pending && state.me?.email !== pending.person) {
    const person = (state.graph?.people || []).find((p) => p.email === pending.person);
    return `This scene needs ${person?.name || pending.person}: log in as them and it runs.`;
  }
  return "";
}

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
  for (const person of state.graph?.people || []) {
    const item = el("li", isMe(person) ? "me" : "");
    const text = el("div");
    text.append(el("b", "", person.name), el("small", "", `${person.role} · may use: ${person.may}`));
    const link = el("a", "", "log in");
    link.href = `/auth/login?hint=${encodeURIComponent(person.email)}`;
    item.append(text, link);
    list.append(item);
  }
  $("#run").disabled = state.busy || !state.me?.logged_in;
  renderScenes();
  $("#runHint").textContent = runHint();
}

// ---------- scenes and switches ----------

function renderScenes() {
  const wrap = $("#scenes");
  wrap.replaceChildren();
  SCENES.forEach((scene, index) => {
    const button = el("button", `${scene.tone}${state.scene === scene.id ? " active" : ""}`);
    button.type = "button";
    // A scene chosen while a request is pending would show that request's result under the new scene.
    button.disabled = state.busy;
    button.append(el("span", "num", String(index + 1)), el("b", "", scene.title), el("small", "", scene.note));
    button.addEventListener("click", () => applyScene(scene));
    wrap.append(button);
  });
}

function applyScene(scene) {
  if (state.busy) return;
  state.scene = scene.id;
  document.querySelector(`input[name="route"][value="${scene.route}"]`).checked = true;
  document.querySelector(`input[name="auth"][value="${scene.auth}"]`).checked = true;
  $("#pkgConcierge").checked = !scene.plain.includes("concierge");
  $("#pkgCustoms").checked = !scene.plain.includes("customs");
  state.result = null;
  renderScenes();
  renderCode();
  renderScene();
  if (scene.person && state.me?.email !== scene.person) {
    sessionStorage.setItem(PENDING_SCENE, scene.id);
    $("#runHint").textContent = runHint();
    return;
  }
  sessionStorage.removeItem(PENDING_SCENE);
  $("#runHint").textContent = runHint();
  if (state.me?.logged_in) run();
}

function switches() {
  const plain = [];
  if (!$("#pkgConcierge").checked) plain.push("concierge");
  if (!$("#pkgCustoms").checked) plain.push("customs");
  return {
    route: document.querySelector('input[name="route"]:checked').value,
    shipment: $("#shipment").value,
    plain_at: plain,
    auth_mode: document.querySelector('input[name="auth"]:checked').value,
  };
}

// ---------- the scene panel ----------

// The scene the switches amount to: the selected one, or the one whose settings they equal.
function currentSceneId(asked) {
  if (state.scene) return state.scene;
  const same = (scene) =>
    scene.route === asked.route &&
    scene.auth === asked.auth_mode &&
    scene.plain.length === asked.plain_at.length &&
    scene.plain.every((id) => asked.plain_at.includes(id)) &&
    (!scene.person || scene.person === state.me?.email);
  return SCENES.find(same)?.id || null;
}

function renderScene() {
  // A result is drawn with the request that produced it: the switches may have moved since it was sent.
  const asked = state.result ? { ...state.result.request, auth_mode: state.result.auth_mode } : switches();
  const sceneId = currentSceneId(asked);
  const people = state.graph?.people || [];
  // Logged out, the panel previews the scene for the person it needs, or for the first of the people. Logged
  // in, it shows that account only: an account that is no Person of the graph has no permissions to show.
  const wanted = SCENES.find((scene) => scene.id === sceneId)?.person;
  const loggedIn = Boolean(state.me?.logged_in);
  const person = loggedIn ? people.find(isMe) : people.find((p) => p.email === wanted) || people[0];
  Scene.render({
    sceneId,
    route: asked.route,
    shipment: asked.shipment,
    plainAt: asked.plain_at,
    authMode: asked.auth_mode,
    person,
    unmatched: loggedIn && !person,
    personName: person?.name || state.me?.name || "The person",
    workflows: state.graph?.workflows || [],
    source: state.graph?.source || "",
    reason: state.graph?.reason || "",
    result: state.result,
  });
}

// ---------- code ----------

function renderCode() {
  const route = document.querySelector('input[name="route"]:checked').value;
  const code = CODE[route];
  $("#codeHint").textContent = code.hint;
  for (const [id, lines] of [["#codeWith", code.with], ["#codeWithout", code.without]]) {
    const pre = $(id);
    pre.replaceChildren();
    lines.forEach((segments, i) => {
      for (const [text, marked] of segments) pre.append(marked ? el("mark", "", text) : document.createTextNode(text));
      if (i < lines.length - 1) pre.append("\n");
    });
  }
}

// ---------- the lane ----------

const MODE_TEXT = {
  package: "with the package",
  plain: "without the package",
  "person-token": "the person's token",
  "no-token": "no token",
};

function verdictOf(step) {
  const gateway = step.gateway || step.to_label;
  if (step.outcome === "delivered") {
    return step.n === 1
      ? [`Admitted by ${gateway}.`, "The gateway exchanged the person's token for the delegated token of the workflow."]
      : [`Admitted by ${gateway}.`, `${step.to_label} received the delegated token, one gateway longer.`];
  }
  if (step.outcome === "kept") return ["No token was sent.", "The target announces no extension, so the package removed X-IK-Token from the request."];
  if (step.outcome === "leaked") return ["The token leaked.", `${step.to_label} is outside the gateways and now holds a token that acts for the person.`];
  if (step.outcome === "refused" && step.status === 403) {
    return [`${gateway} answered 403.`, "The token arrived and was valid. The policy does not allow this path for this person."];
  }
  if (step.outcome === "refused") {
    const why = step.mode === "plain" ? "The call was made without the package, so it carried no token." : "The call carried no valid token.";
    return [`${gateway} answered ${step.status}.`, why];
  }
  return ["The call failed.", step.error || "No answer."];
}

function tokenCard(step, person) {
  const token = step.token;
  if (!token.present) return null;
  const card = el("div", "token");
  card.append(el("h3", "", `X-IK-Token received by ${step.to_label}`));
  const chain = el("div", "chain");
  chain.append(el("span", "link person", person || token.sub || "person"));
  const travel = [...token.chain].reverse();
  travel.forEach((link, i) => {
    chain.append(el("span", "sep", "▸"), el("span", `link${i === travel.length - 1 ? " newest" : ""}`, link.name));
  });
  card.append(chain);
  const facts = el("dl");
  const add = (term, value) => {
    if (value === null || value === undefined || value === "") return;
    facts.append(el("dt", "", term), el("dd", "", String(value)));
  };
  add("sub", token.sub);
  add("iss", token.iss);
  add("aud", Array.isArray(token.aud) ? token.aud.join(", ") : token.aud);
  if (token.exp) add("expires", `in ${Math.max(0, Math.round(token.exp - Date.now() / 1000))} s`);
  add("fingerprint", token.fingerprint);
  card.append(facts);
  return card;
}

function renderLane(result) {
  const lane = $("#lane");
  lane.replaceChildren();
  for (const step of result.steps) {
    const policy = step.outcome === "refused" && step.status === 403;
    const item = el("li", `step ${step.outcome}${policy ? " policy" : ""}`);
    const body = el("div");
    const path = el("div", "path");
    path.append(el("span", "node", step.from_label), el("span", "arrow", "→"));
    path.append(step.gateway ? el("span", "pill gateway", step.gateway) : el("span", "pill none", "no gateway"));
    path.append(el("span", "arrow", "→"), el("span", "node", step.to_label));
    path.append(el("span", "pill proto", String(step.protocol || "").toUpperCase()));
    if (step.mode) path.append(el("span", `pill mode-${step.mode}`, MODE_TEXT[step.mode] || step.mode));
    body.append(path);
    const [head, detail] = verdictOf(step);
    const verdict = el("p", "verdict");
    verdict.append(el("b", "", head), document.createTextNode(` ${detail}`));
    if (step.outcome !== "delivered" && step.outcome !== "kept" && step.error) verdict.append(el("small", "", step.error));
    body.append(verdict);
    const card = tokenCard(step, result.person?.name);
    if (card) body.append(card);
    item.append(el("span", "n", String(step.n)), body);
    lane.append(item);
  }
}

// ---------- audit ----------

const seen = new Set();

function recordItem(entry, fresh) {
  const record = entry.record || {};
  const item = el("li", `rec${fresh ? " fresh" : ""}`);
  item.append(el("time", "", (entry.received_at || "").slice(11, 23)));
  const service = String(record.service || entry.source || "");
  item.append(el("span", `svc${entry.source === "token-service" ? " ts" : ""}`, service));
  const what = el("span", "what");
  const decision = String(record.decision || record.outcome || "");
  const refused = /NOT_|DENIED|ERROR|REFUSED|INVALID|FAILED/i.test(decision);
  what.append(el("b", refused ? "no" : "yes", decision || "record"));
  const parts = [record.action, record.reason, record.subject && `subject ${record.subject}`, record.actor && `actor ${record.actor}`];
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

function listen() {
  const stream = new EventSource("/api/audit/stream");
  stream.addEventListener("audit", (event) => addRecords([JSON.parse(event.data)], true));
}

// ---------- run ----------

async function run() {
  if (state.busy || !state.me?.logged_in) return;
  state.busy = true;
  sessionStorage.removeItem(PENDING_SCENE);
  renderWho();
  const banner = $("#banner");
  banner.className = "banner busy";
  $("#headline").textContent = "Sending the request";
  $("#reply").textContent = "";
  document.querySelectorAll("#ledger .fresh").forEach((node) => node.classList.remove("fresh"));
  // Busy until the result is on the page: a request started in between would be overwritten by this one.
  try {
    const { ok, status, body } = await getJSON("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(switches()),
    });
    if (!ok) {
      banner.className = "banner bad";
      $("#headline").textContent = status === 401 ? "Your login expired: log in again." : `The console answered ${status}.`;
      if (status === 401) await loadMe();
      return;
    }
    await loadGraph();
    state.result = body;
    renderScene();
    banner.className = `banner ${body.summary.tone}`;
    $("#headline").textContent = body.summary.headline;
    $("#reply").textContent = body.answer.reply ? `Answer: ${body.answer.reply}` : "";
    renderLane(body);
    addRecords(body.records || [], true);
  } catch {
    banner.className = "banner bad";
    $("#headline").textContent = "The console could not be reached. Try again.";
  } finally {
    state.busy = false;
    renderWho();
  }
}

// ---------- start ----------

// The people and the workflows, as the graph holds them now (or the shipped file, when it cannot be read).
// Reports whether anything changed, so an unchanged answer redraws nothing.
async function loadGraph() {
  const { body } = await getJSON("/api/graph").catch(() => ({ body: null }));
  if (!body?.people) return false;
  const changed = JSON.stringify(body) !== JSON.stringify(state.graph);
  state.graph = body;
  return changed;
}

// Redraw what the graph feeds, keeping the keyboard focus: the login links and the scene buttons are rebuilt.
function redrawGraph() {
  const focused = document.activeElement;
  const sceneIndex = Array.from($("#scenes").children).indexOf(focused);
  const container = ["#who", "#people"].find((selector) => $(selector).contains(focused));
  const href = container && focused.tagName === "A" ? focused.getAttribute("href") : null;
  renderWho();
  if (sceneIndex >= 0) {
    $("#scenes").children[sceneIndex]?.focus({ preventScroll: true });
  } else if (href !== null) {
    Array.from($(container).querySelectorAll("a"))
      .find((link) => link.getAttribute("href") === href)
      ?.focus({ preventScroll: true });
  }
  renderScene();
}

async function loadMe() {
  const { body } = await getJSON("/api/me");
  state.me = body;
}

async function loadHealth() {
  // An unreachable console is a console whose services cannot be vouched for: both show as down.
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
  renderWho();
  renderScenes();
  renderCode();
  const error = new URLSearchParams(location.search).get("login_error");
  if (error) {
    $("#banner").className = "banner bad";
    $("#headline").textContent = `Login failed: ${error}`;
  }
  document.querySelectorAll('input[name="route"]').forEach((input) => input.addEventListener("change", renderCode));
  // A switch changed by hand ends the selected scene: the panel then describes the switches as they are.
  document.querySelectorAll(".controls input, .controls select").forEach((input) =>
    input.addEventListener("change", () => {
      state.scene = null;
      state.result = null;
      renderScenes();
      renderScene();
    }),
  );
  renderScene();
  $("#run").addEventListener("click", run);
  const recent = await getJSON("/api/audit/recent?limit=30");
  addRecords(recent.body.entries || [], false);
  listen();
  loadHealth();
  setInterval(loadHealth, 15000);
  // The graph can change while the page is open: who may use what is redrawn when it did. One refresh at a
  // time: a slow platform must not queue them up.
  let refreshing = false;
  setInterval(async () => {
    if (state.busy || refreshing) return;
    refreshing = true;
    try {
      const changed = await loadGraph();
      if (changed && !state.busy) redrawGraph();
    } finally {
      refreshing = false;
    }
  }, 15000);
  // A scene that sent the person to the login page runs once they are back as the person it needs.
  const pending = SCENES.find((scene) => scene.id === sessionStorage.getItem(PENDING_SCENE));
  if (pending && state.me?.email === pending.person) applyScene(pending);
}

start();
