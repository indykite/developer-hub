// Copyright (c) 2026 IndyKite
// The two drawings of the page, as nodes and relationships: the provenance and rights around a track,
// and the path of a request through the gateways. Built node by node; text is never used as markup.

const Graphs = (() => {
  const SVG = "http://www.w3.org/2000/svg";
  const el = (tag, attrs = {}, text) => {
    const node = document.createElementNS(SVG, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const short = (text, max) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);
  const first = (name) => String(name || "").split(" ")[0];

  // A node is a box (or a circle for a person) with one or two lines of text.
  function drawNode(svg, node) {
    const group = el("g", { class: `g-node ${node.kind} ${node.tone || ""}`.trim() });
    if (node.kind.startsWith("person")) {
      group.append(el("circle", { cx: node.x, cy: node.y, r: 20 }));
      group.append(el("text", { x: node.x, y: node.y + 36, "text-anchor": "middle" }, node.label));
      if (node.sub) group.append(el("text", { x: node.x, y: node.y + 50, "text-anchor": "middle", class: "sub" }, node.sub));
    } else {
      const w = node.w || 150;
      const h = node.h || 44;
      group.append(el("rect", { x: node.x - w / 2, y: node.y - h / 2, width: w, height: h, rx: node.kind.startsWith("gateway") ? 18 : 8 }));
      group.append(el("text", { x: node.x, y: node.sub ? node.y - 2 : node.y + 4, "text-anchor": "middle" }, node.label));
      if (node.sub) group.append(el("text", { x: node.x, y: node.y + 13, "text-anchor": "middle", class: "sub" }, node.sub));
    }
    svg.append(group);
  }

  const edgeX = (node, side) => node.x + side * (node.kind.startsWith("person") ? 20 : (node.w || 150) / 2);

  // A relationship: a curve from the right of one node to the left of another, with its type on it.
  // `at` is where along the way the label sits (0 = at the source), `under` puts it below the line.
  function drawEdge(svg, from, to, label, tone = "", { lift = 0, at = 0.5, under = false } = {}) {
    const x1 = edgeX(from, 1);
    const x2 = edgeX(to, -1) - 7;
    const mid = (x1 + x2) / 2;
    const d = `M${x1} ${from.y} C ${mid} ${from.y + lift}, ${mid} ${to.y + lift}, ${x2} ${to.y}`;
    svg.append(el("path", { class: `g-edge ${tone}`.trim(), d }));
    svg.append(el("path", { class: `g-edge ${tone}`.trim(), d: `M${x2 - 1} ${to.y - 5} L${x2 + 7} ${to.y} L${x2 - 1} ${to.y + 5}` }));
    if (!label) return;
    // The curve leaves and arrives level, so near either end the label sits beside that end's height.
    const y = at < 0.4 ? from.y : at > 0.6 ? to.y : (from.y + to.y) / 2 + lift;
    svg.append(el("text", { class: `g-rel ${tone}`.trim(), x: x1 + (x2 - x1) * at, y: y + (under ? 15 : -7) }, label));
  }

  // ---------- provenance and rights ----------

  // What the graph gives a person on a track, and the path that gives it.
  function rightsOf(graph, track, me) {
    const created = Boolean(me) && track.creator === me.sub;
    const licensed = Boolean(me?.distributor) && track.licensed_to.includes(me.distributor);
    const use = created || licensed;
    const via = created ? "you created it" : licensed ? "your distributor was granted it" : "no path from you to this track";
    return {
      created,
      licensed,
      use,
      list: [
        { name: "Listen to the track", ok: Boolean(me), why: "open to everyone" },
        { name: "Check the file and read the public record", ok: Boolean(me), why: "open to everyone" },
        { name: "Read the full metadata", ok: use, why: via },
        { name: "Get the evidence pack", ok: use, why: via },
        { name: "Sign the master, grant it", ok: created, why: created ? "you created it" : "only the creator" },
      ],
    };
  }

  function provenance(svg, { graph, track, me }) {
    svg.replaceChildren();
    const people = Object.fromEntries(graph.people.map((p) => [p.sub, p]));
    const record = graph.records.find((r) => r.id === track.record);
    const rights = rightsOf(graph, track, me);
    const isMe = (sub) => Boolean(me) && sub === me.sub;
    const X = { person: 70, mid: 320, track: 590, far: 840 };
    const creator = people[track.creator] || { sub: track.creator, name: "Creator" };

    const creatorNode = { kind: `person ${isMe(creator.sub) ? "me" : ""}`, x: X.person, y: 60, label: first(creator.name), sub: "creator" };
    const trackNode = { kind: "track", x: X.track, y: 130, w: 190, h: 50, label: short(track.title, 24), sub: `Track · ${short(track.artist, 20)}` };
    const nodes = [creatorNode, trackNode];
    const edges = [];
    if (record) {
      const recordNode = { kind: "record", x: X.mid, y: 60, w: 170, label: record.id, sub: `signed ${record.signed_at.slice(0, 10)}` };
      const statusNode = { kind: `status ${record.status}`, x: X.far, y: 60, w: 120, label: record.status, sub: "RecordStatus" };
      nodes.push(recordNode, statusNode);
      edges.push(
        [creatorNode, recordNode, "SIGNED", ""],
        [recordNode, trackNode, "ATTESTS", "", { at: 0.75 }],
        [recordNode, statusNode, "HAS_STATUS", record.status === "valid" ? "" : "bad"],
      );
    }
    edges.push([creatorNode, trackNode, "CREATED", rights.created ? "good" : "", { at: 0.22, under: true, lift: record ? 50 : 0 }]);

    let y = 230;
    for (const distributor of graph.distributors) {
      const granted = track.licensed_to.includes(distributor.id);
      const mine = Boolean(me) && me.distributor === distributor.id;
      const tone = granted ? (mine ? "good" : "") : "none";
      const node = { kind: `distributor ${granted ? "" : "dim"}`, x: X.mid, y, w: 190, label: short(distributor.name, 24), sub: "Distributor" };
      nodes.push(node);
      edges.push([node, trackNode, granted ? "LICENSED" : "not licensed", tone, { at: 0.2 }]);
      const staff = graph.people.filter((p) => p.distributor === distributor.id);
      staff.forEach((person, i) => {
        const staffNode = { kind: `person ${isMe(person.sub) ? "me" : ""}`, x: X.person, y: y + i * 70, label: first(person.name) };
        nodes.push(staffNode);
        edges.push([staffNode, node, "WORKS_FOR", granted && isMe(person.sub) ? "good" : ""]);
      });
      y += Math.max(1, staff.length) * 86;
    }

    // Everyone may check: the track is open to the audience every person belongs to.
    const everyone = { kind: "distributor", x: X.far, y: 200, w: 120, label: "Everyone", sub: "Audience" };
    nodes.push(everyone);
    edges.push([trackNode, everyone, "OPEN_TO", me && !rights.use ? "open" : "", { at: 0.8 }]);
    // Under the audience: the listeners, and you when nothing else links you to this track (a creator
    // looking at someone else's recording), so that you are always somewhere in the picture.
    const drawnAlready = new Set([creator.sub, ...graph.people.filter((p) => p.distributor).map((p) => p.sub)]);
    const listeners = graph.people.filter((p) => p.kind === "listener" || (isMe(p.sub) && !drawnAlready.has(p.sub)));
    listeners.forEach((person, i) => {
      const node = { kind: `person ${isMe(person.sub) ? "me" : ""}`, x: X.far, y: 300 + i * 70, label: first(person.name), sub: person.kind };
      nodes.push(node);
      svg.append(el("path", { class: `g-edge ${isMe(person.sub) ? "open" : ""}`.trim(), d: `M${node.x} ${node.y - 20} L${node.x} ${everyone.y + 29}` }));
      svg.append(el("text", { class: `g-rel ${isMe(person.sub) ? "open" : ""}`.trim(), x: node.x + 48, y: (node.y + everyone.y) / 2 + 6 }, "MEMBER_OF"));
    });

    const height = Math.max(y - 30, 300 + listeners.length * 70) + 20;
    svg.setAttribute("viewBox", `0 0 930 ${height}`);
    svg.style.width = "930px";
    for (const [from, to, label, tone, options] of edges) drawEdge(svg, from, to, label, tone, options);
    nodes.forEach((node) => drawNode(svg, node));
    return rights;
  }

  // ---------- the path of the request ----------

  // The tree of services a list of paths makes, each node knowing the row of each of its leaves.
  function tree(paths) {
    const root = { id: paths[0]?.[0], children: [], rows: [] };
    paths.forEach((path, row) => {
      let node = root;
      node.rows.push(row);
      for (const id of path.slice(1)) {
        let child = node.children.find((c) => c.id === id);
        if (!child) {
          child = { id, children: [], rows: [] };
          node.children.push(child);
        }
        child.rows.push(row);
        node = child;
      }
    });
    return root;
  }

  const TONE = { delivered: "good", refused: "bad", failed: "bad" };

  function path(svg, { paths, steps, labels, gateways, personName, sent }) {
    svg.replaceChildren();
    if (!paths.length) {
      svg.setAttribute("viewBox", "0 0 600 10");
      return;
    }
    const rowH = 92;
    const height = paths.length * rowH + 10;
    const depth = Math.max(...paths.map((p) => p.length));
    const width = 120 + depth * 300;
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.style.width = `${width}px`;
    const rowY = (rows) => (rows.reduce((a, b) => a + b, 0) / rows.length) * rowH + rowH / 2 - 4;
    const stepOf = (from, to) => (steps || []).find((s) => s.from === from && s.to === to);

    const root = tree(paths);
    const person = { kind: "person me", x: 46, y: rowY(root.rows), label: first(personName), sub: sent ? "" : "" };
    const drawn = [person];
    const links = [];

    function place(node, parent, parentNode, level) {
      const step = stepOf(parent, node.id);
      const tone = step ? TONE[step.outcome] || "" : "";
      const y = rowY(node.rows);
      const gatewayDown = step && step.outcome !== "delivered" && step.refused_by !== "service";
      const gatewayNode = {
        kind: "gateway",
        tone: step ? (gatewayDown ? "bad" : "good") : "",
        x: 190 + level * 300,
        y,
        w: 124,
        label: gateways[node.id] || node.id,
        sub: !step ? "Agent Gateway" : gatewayDown ? (step.refused_by === "intent" ? "intent refused" : `HTTP ${step.status || "?"}`) : "admitted",
      };
      const reached = step && (step.outcome === "delivered" || step.refused_by === "service");
      const chain = step?.token?.present ? `token chain of ${step.token.chain.length}` : "";
      const serviceNode = {
        kind: "service",
        tone: !step ? "" : step.outcome === "delivered" ? "good" : reached ? "warn" : "",
        x: 334 + level * 300,
        y,
        w: 124,
        label: labels[node.id] || node.id,
        sub: !step ? "" : step.outcome === "delivered" ? chain : reached ? "not allowed for you" : "not reached",
      };
      drawn.push(gatewayNode, serviceNode);
      // Only the first call is labelled: every later one carries the delegated token, as the caption says.
      links.push([parentNode, gatewayNode, level === 0 ? "your token" : "", step ? (gatewayDown ? "bad" : "good") : ""]);
      links.push([gatewayNode, serviceNode, "", reached ? (step.outcome === "delivered" ? "good" : "warn") : ""]);
      node.children.forEach((child) => place(child, node.id, serviceNode, level + 1));
      return tone;
    }

    place(root, "console", person, 0);
    for (const [from, to, label, tone] of links) drawEdge(svg, from, to, label, tone, { under: true, at: 0.5 });
    drawn.forEach((node) => drawNode(svg, node));
  }

  return { provenance, path, rightsOf };
})();
