// Copyright (c) 2026 IndyKite
// The scene panel: the use case in words, the path of the request as a diagram that colours in after
// a run, and what the dataset's graph allows the person. Text from the fleet is written with
// textContent; the diagrams are built node by node, never from markup.

const Scene = (() => {
  const SVG = "http://www.w3.org/2000/svg";
  const svgEl = (tag, attrs = {}, text) => {
    const node = document.createElementNS(SVG, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const html = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  const SERVICES = {
    concierge: { label: "Freight Concierge", sub: "A2A agent", gateway: "iag-concierge" },
    customs: { label: "Customs Agent", sub: "A2A agent", gateway: "iag-customs" },
    tracking: { label: "Tracking server", sub: "MCP server", gateway: "iag-tracking" },
    "partner-rates": { label: "Partner rates", sub: "no gateway", gateway: null },
  };
  // The services a route goes through, in order, after the entry agent.
  const ROUTES = {
    track: ["concierge", "tracking"],
    customs: ["concierge", "customs", "tracking"],
    rates: ["concierge", "partner-rates"],
  };

  const TEXT = {
    two: {
      title: "Two hops: an agent calls an MCP server",
      story:
        "Someone at the freight desk asks where a shipment is. The Freight Concierge does not know: it calls the " +
        "shipment_status tool of the tracking MCP server. Both sit behind their own Agent Gateway.",
      asked: "Where is shipment {shipment}?",
      watch:
        "The tracking server receives a token for the same person, with two gateways in its chain. It never sees " +
        "the person's own Auth0 token.",
      why:
        "The server can act for the person, and can prove who asked and through which agents, without any of them " +
        "sharing a credential.",
    },
    three: {
      title: "Three hops: an agent asks an agent that calls an MCP server",
      story:
        "A customs question goes one step further. The concierge hands it to the Customs Agent, which looks the " +
        "shipment up on the tracking server. Three gateways, one token, re-issued at each of them.",
      asked: "What is the customs status of shipment {shipment}?",
      watch: "The chain grows by exactly one gateway per row. The subject stays the person all the way.",
      why:
        "Each hop only adds itself. No agent can drop an earlier hop or pretend the request came from somewhere " +
        "else: the Token Service builds the chain, not the agents.",
    },
    plain: {
      title: "Without the package: the next gateway refuses",
      story:
        "The same tracking request, but the concierge makes its outbound call with the MCP SDK's own HTTP client, " +
        "as code written without the package would.",
      asked: "Where is shipment {shipment}?",
      watch: "iag-tracking answers 401. The concierge had the token; it just never sent it.",
      why:
        "A gateway does not guess who a call is for. Propagation is the agent's job, and without it a multi-agent " +
        "workflow stops at the first hop.",
    },
    second: {
      title: "Broken at the second hop",
      story:
        "The concierge uses the package, the Customs Agent does not. This is the usual way a chain breaks in " +
        "practice: one team's agent is updated, the next one is not.",
      asked: "What is the customs status of shipment {shipment}?",
      watch: "Row 2 is green, row 3 is red. The token reached customs and stopped there.",
      why: "Every agent on the path has to send the token on. The page shows exactly which one did not.",
    },
    partner: {
      title: "A service outside the gateways gets no token",
      story:
        "The concierge calls a partner's rates service that no gateway protects. A developer set X-IK-Token on " +
        "the request by hand, by mistake.",
      asked: "What is the partner's EUR to CAD rate?",
      watch: "The partner answers, and reports that no token arrived.",
      why:
        "The package sends the token only to a target that announces the delegated token extension. A gateway " +
        "announces it; a third party does not, so the header is removed before the request leaves.",
    },
    leak: {
      title: "The leak the package prevents",
      story:
        "The same call and the same hand-set header, sent with a plain HTTP client. Nothing checks where the " +
        "request is going.",
      asked: "What is the partner's EUR to CAD rate?",
      watch: "The partner now shows a token card: a token that acts for the person, in a third party's hands.",
      why:
        "A delegated token is a credential. Whoever holds it can call the next gateway as that person until it " +
        "expires. This scene is the reason the package checks the target first.",
    },
    policy: {
      title: "The token arrives, the policy says no",
      story:
        "Percival works in the warehouse. He may track shipments, but customs questions are not his. He asks one " +
        "anyway, and every agent on the way uses the package correctly.",
      asked: "What is the customs status of shipment {shipment}?",
      watch: "iag-concierge admits him. iag-customs receives a valid token and answers 403.",
      why:
        "Carrying the token is not permission. Each gateway asks the platform whether this person may reach it " +
        "over this exact chain, and the answer comes from the graph below.",
    },
    door: {
      title: "No token at the door",
      story: "The console sends the request without any Authorization header.",
      asked: "Where is shipment {shipment}?",
      watch: "One row only: iag-concierge answers 401 and nothing behind it is called.",
      why: "A workflow starts with a person. Without one there is no delegated token to issue, and no chain.",
    },
  };

  const GENERIC = {
    track: "A tracking request: the Freight Concierge calls the tracking MCP server.",
    customs: "A customs request: the Freight Concierge asks the Customs Agent, which calls the tracking MCP server.",
    rates: "A rates request: the Freight Concierge calls a partner service that no gateway protects.",
  };

  // ---------- text ----------

  function renderText(view) {
    const text = TEXT[view.sceneId];
    const facts = document.querySelector("#sceneFacts");
    facts.replaceChildren();
    const add = (term, value) => facts.append(html("dt", "", term), html("dd", "", value));
    const path = ROUTES[view.route].map((id) => SERVICES[id].label).join(" → ");
    if (text) {
      document.querySelector("#sceneKicker").textContent = "The use case, and what to look for.";
      document.querySelector("#sceneTitle").textContent = text.title;
      document.querySelector("#sceneStory").textContent = text.story;
      add("The person asks", text.asked.replace("{shipment}", view.shipment));
      add("Path", `${view.personName} → ${path}`);
      add("What to watch", text.watch);
      add("Why it matters", text.why);
      return;
    }
    document.querySelector("#sceneKicker").textContent = "Your own combination of switches.";
    document.querySelector("#sceneTitle").textContent = "A request of your own";
    document.querySelector("#sceneStory").textContent = GENERIC[view.route];
    add("Path", `${view.personName} → ${path}`);
    const plain = view.plainAt.map((id) => SERVICES[id].label);
    add("Outbound calls", plain.length ? `Without the package at: ${plain.join(", ")}.` : "Every agent uses the package.");
    const sends = { delegation: "The person's access token.", tampered: "The person's token with a broken signature.", none: "No token." };
    add("The console sends", sends[view.authMode]);
  }

  // ---------- the path of the request ----------

  const TONE = { delivered: "good", kept: "good", refused: "bad", failed: "bad", leaked: "bad" };

  function toneOf(step) {
    if (!step) return "";
    if (step.outcome === "refused" && step.status === 403) return "warn";
    return TONE[step.outcome] || "";
  }

  function node(svg, { x, y, w, h, kind, tone, label, sub }) {
    const group = svgEl("g", { class: `g-node ${kind} ${tone || ""}`.trim() });
    if (kind === "person") {
      group.append(svgEl("circle", { cx: x, cy: y, r: 22 }));
      group.append(svgEl("text", { x, y: y - 30, "text-anchor": "middle" }, label));
    } else {
      group.append(svgEl("rect", { x: x - w / 2, y: y - h / 2, width: w, height: h, rx: kind === "gateway" ? 16 : 7 }));
      group.append(svgEl("text", { x, y: sub ? y - 2 : y + 4, "text-anchor": "middle" }, label));
      if (sub) group.append(svgEl("text", { x, y: y + 13, "text-anchor": "middle", class: "sub" }, sub));
    }
    svg.append(group);
  }

  function edge(svg, x1, x2, y, { tone, plain, label }) {
    svg.append(svgEl("path", { class: `g-edge ${tone || ""} ${plain ? "plain" : ""}`.trim(), d: `M${x1} ${y} L${x2 - 7} ${y}` }));
    svg.append(svgEl("path", { class: `g-edge ${tone || ""}`.trim(), d: `M${x2 - 8} ${y - 5} L${x2} ${y} L${x2 - 8} ${y + 5}` }));
    // Under the line, below the boxes: the gap between two boxes is narrower than the label.
    if (label) svg.append(svgEl("text", { class: `g-label ${tone || ""}`.trim(), x: (x1 + x2) / 2, y: y + 38 }, label));
  }

  function renderFlow(view) {
    const svg = document.querySelector("#flowGraph");
    svg.replaceChildren();
    const services = ROUTES[view.route];
    // One step per service, in order; a step that is missing was never reached.
    const steps = view.result ? services.map((id, i) => view.result.steps.find((s) => s.n === i + 1 && s.to === id)) : [];
    const columns = [{ kind: "person", label: view.personName.split(" ")[0] }];
    services.forEach((id, i) => {
      const service = SERVICES[id];
      const tone = toneOf(steps[i]);
      const arrived = steps[i] && ["delivered", "kept", "leaked"].includes(steps[i].outcome);
      if (service.gateway) {
        const refusedHere = steps[i] && steps[i].outcome !== "delivered";
        const status = refusedHere && steps[i].status ? `HTTP ${steps[i].status}` : arrived ? "admitted" : "Agent Gateway";
        columns.push({ kind: "gateway", label: service.gateway, sub: status, tone, step: steps[i], index: i });
      }
      const chain = arrived && steps[i].token.present ? `chain of ${steps[i].token.chain.length}` : service.sub;
      const reached = arrived ? (steps[i].outcome === "leaked" ? "bad" : "good") : "";
      const sub = steps[i]?.outcome === "kept" ? "no token arrived" : steps[i]?.outcome === "leaked" ? "token leaked" : chain;
      columns.push({ kind: "service", label: service.label, sub, tone: reached, step: steps[i], index: i });
    });
    const gap = 140;
    const width = 70 + (columns.length - 1) * gap + 80;
    // Drawn at its natural size, so a short route is not blown up and a long one scrolls on a narrow screen.
    svg.setAttribute("viewBox", `0 0 ${width} 118`);
    svg.style.width = `${width}px`;
    const y = 52;
    columns.forEach((column, i) => {
      column.x = 50 + i * gap;
      column.w = column.kind === "gateway" ? 112 : 118;
      column.h = 44;
    });
    for (let i = 1; i < columns.length; i += 1) {
      const from = columns[i - 1];
      const to = columns[i];
      const x1 = from.x + (from.kind === "person" ? 22 : from.w / 2);
      const x2 = to.x - to.w / 2;
      const caller = to.index === 0 ? null : services[to.index - 1];
      // The call into a hop is made by the service before it: dashed when that service skips the package.
      const intoHop = from.kind !== "gateway";
      const plain = intoHop && caller && view.plainAt.includes(caller);
      let label = "";
      let tone = "";
      if (intoHop) {
        if (to.index === 0) label = view.authMode === "none" ? "no token" : "person's token";
        else label = plain ? "plain client" : "the package";
        if (to.step) tone = to.kind === "gateway" ? (to.step.outcome === "delivered" ? "good" : toneOf(to.step)) : toneOf(to.step);
      } else {
        label = to.step?.outcome === "delivered" ? "X-IK-Token" : "";
        tone = to.step?.outcome === "delivered" ? "good" : "";
      }
      edge(svg, x1, x2, y, { tone, plain, label });
    }
    columns.forEach((column) => node(svg, { ...column, y }));
    const caption = document.querySelector("#flowCaption");
    caption.textContent = view.result
      ? view.result.summary.headline
      : "Grey until a request is sent. Then each part shows what happened there.";
  }

  // ---------- what the graph allows ----------

  function allowed(person, workflows, chain) {
    return workflows.filter((wf) => person.workflows.includes(wf.id) && chain.every((id, i) => wf.path[i] === id));
  }

  function renderSource(view) {
    const note = document.querySelector("#policySource");
    if (view.source === "graph") {
      note.textContent =
        "Read from the knowledge graph just now: the Person nodes, their CAN_TRIGGER edges and the INVOKES paths of " +
        "the workflows. The allowed and refused lines are worked out from them; the gateways ask the platform themselves.";
    } else {
      note.textContent = `Not read from the graph (${view.reason || "no answer"}). Shown from the file shipped with the console, which mirrors the dataset.`;
    }
  }

  function renderPolicy(view) {
    renderSource(view);
    const svg = document.querySelector("#policyGraph");
    svg.replaceChildren();
    const asks = document.querySelector("#policyAsks");
    asks.replaceChildren();
    const caption = document.querySelector("#policyCaption");
    const person = view.person;
    if (!person) {
      svg.setAttribute("viewBox", "0 0 760 10");
      caption.textContent = view.unmatched
        ? `${view.personName} is logged in but is no Person of the graph: every gateway refuses them.`
        : "Log in as one of the people to see what the graph allows them.";
      return;
    }
    const workflows = view.workflows;
    // The gateways this route asks, each with the chain it sends: every gateway up to and including itself.
    const gated = ROUTES[view.route].filter((id) => SERVICES[id].gateway);
    const needed = new Set();
    const rows = workflows.map((wf, row) => ({ wf, y: 44 + row * 78 }));
    // A graph without any workflow path still shows the person, and every gateway refusing.
    const height = 44 + Math.max(0, rows.length - 1) * 78 + 46;
    svg.setAttribute("viewBox", `0 0 900 ${height}`);
    const personY = rows.length ? (rows[0].y + rows[rows.length - 1].y) / 2 : 44;
    gated.forEach((id, i) => {
      const chain = gated.slice(0, i + 1);
      const matches = allowed(person, workflows, chain);
      matches.forEach((wf) => chain.forEach((hop) => needed.add(`${wf.id}/${hop}`)));
      const item = html("li", matches.length ? "yes" : "no");
      item.append(html("b", "", matches.length ? "allowed" : "refused"));
      const text = html("span");
      text.append(
        html("code", "", SERVICES[id].gateway),
        document.createTextNode(` asks: may ${person.name.split(" ")[0]} reach me over the chain [${chain.join(", ")}]? `),
        document.createTextNode(
          matches.length
            ? `Yes: ${matches.map((wf) => wf.id).join(" and ")} ${matches.length > 1 ? "have" : "has"} that path.`
            : "No workflow they can trigger has that path.",
        ),
      );
      item.append(text);
      asks.append(item);
    });
    rows.forEach(({ wf, y }) => {
      const can = person.workflows.includes(wf.id);
      // Person -> Workflow
      svg.append(svgEl("path", { class: `g-edge ${can ? "" : "missing"}`.trim(), d: `M72 ${personY} C 130 ${personY}, 130 ${y}, 188 ${y}` }));
      svg.append(svgEl("text", { class: `g-rel ${can ? "" : "missing"}`.trim(), x: 132, y: y + (y < personY ? -8 : 16) }, can ? "CAN_TRIGGER" : "no CAN_TRIGGER"));
      node(svg, { x: 250, y, w: 124, h: 40, kind: "workflow", label: wf.id, sub: wf.name });
      wf.path.forEach((hop, i) => {
        const x = 420 + i * 160;
        const prevX = i === 0 ? 250 + 62 : 420 + (i - 1) * 160 + 56;
        edge(svg, prevX, x - 56, y, { tone: "", plain: false, label: "" });
        svg.append(svgEl("text", { class: "g-rel", x: (prevX + x - 56) / 2, y: y - 8 }, "INVOKES"));
        const on = needed.has(`${wf.id}/${hop}`);
        // An Agent node the console cannot name is shown by its id in the graph.
        const label = SERVICES[hop]?.gateway || (hop.length > 16 ? `${hop.slice(0, 14)}…` : hop);
        node(svg, { x, y, w: 112, h: 40, kind: `gateway ${on ? "good" : ""}`.trim(), label, sub: "Agent node" });
      });
    });
    node(svg, { x: 50, y: personY, kind: "person", label: person.name.split(" ")[0] });
    const count = person.workflows.length;
    caption.textContent =
      count === 0
        ? `${person.name} can trigger no workflow: every gateway refuses.`
        : `${person.name} can trigger ${count} workflow${count > 1 ? "s" : ""}. Green gateways are the ones this route is allowed to reach.`;
  }

  function render(view) {
    renderText(view);
    renderFlow(view);
    renderPolicy(view);
  }

  return { render };
})();
