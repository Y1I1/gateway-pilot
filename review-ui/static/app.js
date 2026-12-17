// Review desk front end. Every value shown comes from the local server's /api responses,
// which come from GitHub (live) or from a capture of GitHub responses (offline, bannered).
// Text from GitHub is always inserted with textContent, never as HTML.
"use strict";

const $ = (id) => document.getElementById(id);
const state = { cards: [], open: -1, seen: new Set(), lastFocus: null };

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
function svg(tag, attrs, ...kids) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
  kids.flat().forEach((kid) => kid && el.append(kid));
  return el;
}

const short = (sha) => (sha ? sha.slice(0, 7) : "unknown");
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
function when(iso) {
  if (!iso) return "unknown time";
  return new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
const VERDICT = { success: "Passed", failure: "Blocked", error: "Blocked", pending: "Pending", none: "No verdict" };
const TONE = { success: "ok", failure: "bad", error: "bad", pending: "warn", none: "warn" };
const plainText = (md) => md.replace(/<!--[\s\S]*?-->/g, "").replace(/^#+\s*/gm, "").replace(/[`*]/g, "").replace(/\s+/g, " ").trim();
const clip = (text, n) => (text.length > n ? `${text.slice(0, n).replace(/\s+\S*$/, "")}…` : text);
const link = (href, text, cls) => h("a", { href, target: "_blank", rel: "noopener", class: cls, text });
const tag = (text, tone) => h("span", { class: `tag tone-${tone || "plain"}` }, h("span", { class: "tag-dot", "aria-hidden": "true" }), text);

function hashNum(text) { let n = 2166136261; for (const c of text) n = Math.imul(n ^ c.charCodeAt(0), 16777619); return n >>> 0; }
function avatar(login) {
  const hue = hashNum(login) % 360;
  const letters = login.replace(/\[bot\]$/, "").split(/[-_\s]/).filter(Boolean).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  return h("span", { class: "avatar", style: `--hue:${hue}`, title: login, "aria-hidden": "true", text: letters || "?" });
}

async function api(path) {
  const res = await fetch(path, { cache: "no-store" });
  const body = await res.json();
  if (!res.ok) throw new Error(body.error || `HTTP ${res.status}`);
  return body;
}

// ---------------------------------------------------------------- shell

function showMode(meta) {
  const m = $("mode");
  m.className = `mode ${meta.mode}`;
  m.textContent = meta.mode === "offline"
    ? `Offline capture from ${when(meta.captured_at)}. Not live.`
    : `Live from GitHub · ${meta.repo} · fetched ${when(meta.fetched_at)}`;
  const c = meta.config;
  $("config").textContent = `Policy from review-gateway.yml: ${c.min_approvals} human approval on the latest commit; ` +
    `checks ${c.required_checks.join(", ")} must pass; approvals by ${c.excluded_reviewers.join(", ")} never count.`;
}

function setNav(which) {
  $("nav-board").setAttribute("aria-current", which === "board" ? "page" : "false");
  $("nav-audit").setAttribute("aria-current", which === "audit" ? "page" : "false");
}

function hero(hello, line, stats) {
  $("hero").querySelector(".hero-hello").textContent = hello;
  $("hero-line").textContent = line;
  $("hero-stats").replaceChildren(...(stats || []).map((s) =>
    h("li", { class: `stat tone-${s.tone}` }, h("span", { class: "stat-value", text: s.value }), h("span", { class: "stat-label", text: s.label }))));
}

// ---------------------------------------------------------------- board

const LANES = [
  { id: "human", title: "Needs a human", hint: "Tests pass; waiting for a person to approve", tone: "bad" },
  { id: "fix", title: "Needs fixing", hint: "The author has work to do first", tone: "warn" },
  { id: "ready", title: "Ready to merge", hint: "Every gateway rule is met", tone: "ok" },
  { id: "done", title: "Recently closed", hint: "Kept for their audit history", tone: "plain" },
];

const RULES = [
  { label: "Human approval", codes: ["NO_HUMAN_APPROVAL", "INSUFFICIENT_APPROVALS", "STALE_APPROVAL", "SELF_APPROVAL", "BOT_APPROVAL", "EXCLUDED_REVIEWER"] },
  { label: "Required tests", codes: ["CHECK_MISSING", "CHECK_FAILED", "CHECK_ON_OLD_COMMIT"] },
  { label: "No changes requested", codes: ["CHANGES_REQUESTED"] },
  { label: "Readable data", codes: ["MALFORMED_SNAPSHOT", "MALFORMED_CONFIG", "INTERNAL_ERROR"] },
];
const rulesMet = (codes) => RULES.map((r) => ({ ...r, met: !r.codes.some((c) => codes.includes(c)) }));

function dots(items) {
  return h("span", { class: "dots", role: "img", "aria-label": `${items.filter((i) => i.met).length} of ${items.length} met` },
    items.map((i) => h("span", { class: `dot ${i.met ? "on" : ""}`, title: `${i.label}: ${i.met ? "met" : "not met"}` })));
}

function prCard(pr) {
  const open = pr.state === "open";
  const rules = rulesMet(pr.codes || []);
  const met = rules.filter((r) => r.met).length;
  return h("button", { type: "button", class: `pr-card lane-${pr.lane}`, onclick: () => openPR(pr.number) },
    h("span", { class: "tags" },
      tag(pr.author_is_bot ? "AI agent" : "Human", pr.author_is_bot ? "agent" : "plain"),
      open ? tag(VERDICT[pr.gateway] || pr.gateway, TONE[pr.gateway]) : tag(pr.merged_at ? "Merged" : "Closed", pr.merged_at ? "ok" : "plain")),
    h("span", { class: "pr-title", text: pr.title }),
    pr.note && plainText(pr.note) ? h("span", { class: "pr-note", text: plainText(pr.note) }) : null,
    open ? h("span", { class: "rules" }, dots(rules), h("span", { text: `${met} of ${rules.length} gateway rules met` })) : null,
    h("span", { class: "pr-foot" }, avatar(pr.author),
      h("span", { class: "pr-num", text: `#${pr.number}` }),
      h("span", { class: "pr-when", text: open ? `Updated ${when(pr.updated_at)}` : pr.merged_at ? `Merged ${when(pr.merged_at)}` : "Closed" })));
}

async function showBoard() {
  setNav("board");
  closeDrawer();
  state.cards = [];
  $("view").replaceChildren(h("p", { class: "loading", text: "Reading pull requests from GitHub…" }));
  try {
    const data = await api("/api/queue");
    showMode(data.meta);
    const all = [...data.prs, ...data.closed];
    const count = (id) => all.filter((p) => p.lane === id).length;
    const waiting = count("human");
    hero("Review desk",
      waiting ? `${plural(waiting, "change")} ${waiting === 1 ? "is" : "are"} waiting for a human.` : "Nothing is waiting for a human right now.",
      [
        { value: count("human"), label: "need a human", tone: "bad" },
        { value: count("fix"), label: "need fixing", tone: "warn" },
        { value: count("ready"), label: "ready to merge", tone: "ok" },
        { value: data.prs.filter((p) => p.author_is_bot).length, label: "open from AI agents", tone: "agent" },
      ]);
    $("view").replaceChildren(h("div", { class: "board" }, LANES.map((lane) => {
      const prs = all.filter((p) => p.lane === lane.id);
      return h("section", { class: `lane tone-${lane.tone}`, "aria-label": lane.title },
        h("header", { class: "lane-head" },
          h("h2", {}, h("span", { class: "lane-dot", "aria-hidden": "true" }), lane.title, h("span", { class: "lane-count", text: prs.length })),
          h("p", { text: lane.hint })),
        prs.length ? prs.map(prCard) : h("p", { class: "lane-empty", text: "Nothing here." }));
    })));
  } catch (err) {
    $("view").replaceChildren(h("p", { class: "error-box", text: `Could not load pull requests: ${err.message}` }));
  }
}

// ---------------------------------------------------------------- one pull request

async function openPR(number) {
  setNav("board");
  $("view").replaceChildren(h("p", { class: "loading", text: `Opening pull request #${number}…` }));
  window.scrollTo({ top: 0 });
  try {
    const d = await api(`/api/pr/${number}`);
    showMode(d.meta);
    renderPR(d);
  } catch (err) {
    $("view").replaceChildren(h("p", { class: "error-box", text: `Could not load #${number}: ${err.message}` }));
  }
}

function renderPR(d) {
  const p = d.pr;
  const st = d.posted_status ? d.posted_status.state : "none";
  const required = d.recheck.config.required_checks;
  const passed = required.filter((n) => d.checks.some((c) => c.name === n && c.conclusion === "success")).length;
  const human = d.recheck.reasons.some((r) => RULES[0].codes.includes(r.code));

  hero(`#${p.number} · ${p.author}${p.author_is_bot ? ", an AI agent" : ""}`, p.title, [
    { value: VERDICT[st], label: "gateway verdict", tone: TONE[st] },
    { value: human ? "Missing" : "Given", label: "human approval", tone: human ? "bad" : "ok" },
    { value: `${passed}/${required.length}`, label: "required tests passed", tone: passed === required.length ? "ok" : "bad" },
    { value: d.audit.chain.ok ? "Intact" : "Broken", label: `audit chain, ${d.audit.chain.records} records`, tone: d.audit.chain.ok ? "ok" : "bad" },
  ]);

  state.cards = buildCards(d, { st, passed, required });
  state.seen = new Set();
  const col = (title, hint, filter) => h("section", { class: "lane" },
    h("header", { class: "lane-head" }, h("h2", { text: title }), h("p", { text: hint })),
    state.cards.map((c, i) => (filter(c) ? reviewCard(c, i) : null)));

  $("view").replaceChildren(
    h("div", { class: "pr-bar" },
      h("button", { type: "button", class: "btn ghost small", onclick: showBoard }, "Back to the board"),
      h("span", { class: "branch" }, h("code", { text: p.head_ref }), " into ", h("code", { text: p.base_ref }), ` at ${short(p.head_sha)}`),
      h("span", { class: "read-meter", id: "read-meter" })),
    h("div", { class: "board board-3" },
      col("1. Read the change", `${plural(state.cards.filter((c) => c.group === "change").length, "piece")}, one card each`, (c) => c.group === "change"),
      col("2. Check the evidence", "What the gateway saw and recorded", (c) => c.group === "evidence"),
      col("3. Decide", p.state === "closed" ? "Already decided" : "Approve on GitHub", (c) => c.group === "decide")));
  updateMeter();
}

function buildCards(d, s) {
  const p = d.pr;
  const cards = [{
    group: "change", tone: "blue", tags: [["Overview", "blue"]], title: "What this pull request asks for",
    note: p.body ? clip(plainText(p.body), 140) : "The author wrote no description.",
    meta: `+${p.additions} −${p.deletions} across ${plural(p.changed_files, "file")}`,
    render: () => overview(d),
  }];
  const parts = [];
  d.files.forEach((f) => {
    if (!f.hunks.length) parts.push({ f, hunk: null, hi: 0, of: 1 });
    f.hunks.forEach((hunk, hi) => parts.push({ f, hunk, hi, of: f.hunks.length }));
  });
  parts.forEach((c, i) => cards.push({
    group: "change", tone: c.f.filename.startsWith("tests/") ? "lilac" : "sky",
    tags: [[c.f.filename.startsWith("tests/") ? "Test code" : "App code", c.f.filename.startsWith("tests/") ? "lilac" : "blue"], [`Piece ${i + 1} of ${parts.length}`, "plain"]],
    title: c.f.filename.split("/").pop(),
    path: c.f.filename,
    preview: c.hunk ? c.hunk.lines.filter((l) => l.startsWith("+") || l.startsWith("-")).slice(0, 3) : [],
    meta: c.hunk ? `+${c.hunk.added} −${c.hunk.removed}` : c.f.status,
    render: () => change(c),
  }));
  cards.push({
    group: "evidence", tone: s.passed === s.required.length ? "green" : "pink", tags: [["Tests", s.passed === s.required.length ? "ok" : "bad"]],
    title: `${s.passed} of ${s.required.length} required suites passed`, note: `On commit ${short(p.head_sha)}. Older commits do not count.`,
    render: () => tests(d),
  });
  cards.push({
    group: "evidence", tone: s.st === "success" ? "green" : "pink", tags: [["Gateway verdict", TONE[s.st]]], stamp: VERDICT[s.st],
    title: d.posted_status ? d.posted_status.description : "No verdict posted yet",
    note: d.recheck.matches_posted ? "Re-checked here with the gateway's own code: it matches." : "Re-check does not match the posted verdict.",
    render: () => verdict(d),
  });
  cards.push({
    group: "evidence", tone: "lilac", tags: [["Audit trail", d.audit.chain.ok ? "ok" : "bad"]],
    title: `${plural(d.audit.entries.length, "recorded decision")} for this PR`,
    note: d.audit.chain.ok ? `Hash chain of ${d.audit.chain.records} records verified.` : `Chain check failed: ${d.audit.chain.problem}`,
    fingerprints: d.audit.entries.map((e) => e.hash),
    render: () => audit(d),
  });
  cards.push({
    group: "decide", tone: "peach", tags: [[p.state === "closed" ? "Outcome" : "Your call", "warn"]],
    title: p.state === "closed" ? (p.merged_at ? `Merged ${when(p.merged_at)}` : "Closed without merging") : "Approve or request changes on GitHub",
    note: p.state === "closed" ? "Nothing left to decide." : "This app is read-only. Your approval goes through GitHub so the gateway records it.",
    render: () => decision(d),
  });
  return cards;
}

function reviewCard(c, i) {
  return h("button", { type: "button", class: `review-card bg-${c.tone}`, id: `card-${i}`, onclick: () => openDrawer(i) },
    h("span", { class: "card-top" }, h("span", { class: "tags" }, c.tags.map(([t, tone]) => tag(t, tone))),
      h("span", { class: "seen", text: "Read", "aria-hidden": "true" })),
    c.stamp ? h("span", { class: `mini-stamp tone-${c.tone === "green" ? "ok" : "bad"}`, text: c.stamp }) : null,
    h("span", { class: "card-title", text: c.title }),
    c.path ? h("code", { class: "card-path", text: c.path }) : null,
    c.preview && c.preview.length ? h("span", { class: "card-preview" }, c.preview.map((l) =>
      h("span", { class: l.startsWith("+") ? "add" : "del", text: l.length > 52 ? `${l.slice(0, 52)}…` : l }))) : null,
    c.note ? h("span", { class: "card-note", text: c.note }) : null,
    c.fingerprints && c.fingerprints.length ? h("span", { class: "fp-row" }, fingerprintChain(c.fingerprints, 26)) : null,
    c.meta ? h("span", { class: "card-meta", text: c.meta }) : null);
}

function updateMeter() {
  const m = $("read-meter");
  if (!m) return;
  const items = state.cards.map((c, i) => ({ label: c.title, met: state.seen.has(i) }));
  m.replaceChildren(dots(items), h("span", { text: `${state.seen.size} of ${state.cards.length} cards read` }));
  state.cards.forEach((c, i) => { const el = $(`card-${i}`); if (el) el.classList.toggle("is-seen", state.seen.has(i)); });
}

// ---------------------------------------------------------------- drawer

function openDrawer(i) {
  if (i < 0 || i >= state.cards.length) return;
  if (state.open < 0) state.lastFocus = document.activeElement;
  state.open = i;
  state.seen.add(i);
  const c = state.cards[i];
  $("drawer").className = `drawer bg-${c.tone}`;
  $("drawer-tags").replaceChildren(...c.tags.map(([t, tone]) => tag(t, tone)));
  $("drawer-title").textContent = c.path || c.title;
  $("drawer-body").replaceChildren(...c.render());
  $("drawer-pos").textContent = `Card ${i + 1} of ${state.cards.length}`;
  $("drawer-prev").disabled = i === 0;
  $("drawer-next").disabled = i === state.cards.length - 1;
  $("drawer").hidden = false;
  $("scrim").hidden = false;
  $("drawer-body").scrollTop = 0;
  $("drawer-title").focus();
  updateMeter();
}

function closeDrawer() {
  if (state.open < 0) return;
  state.open = -1;
  $("drawer").hidden = true;
  $("scrim").hidden = true;
  if (state.lastFocus) state.lastFocus.focus();
}

// ---------------------------------------------------------------- card contents

function overview(d) {
  const p = d.pr;
  return [
    h("dl", { class: "facts" },
      h("dt", { text: "Title" }), h("dd", { text: p.title }),
      h("dt", { text: "Author" }), h("dd", { text: `${p.author}${p.author_is_bot ? " (bot account)" : ""}` }),
      h("dt", { text: "Opened" }), h("dd", { text: when(p.created_at) }),
      p.state === "closed" ? [h("dt", { text: "Outcome" }), h("dd", { text: p.merged_at ? `Merged ${when(p.merged_at)}${p.merged_by ? ` by ${p.merged_by}` : ""}` : "Closed without merging" })] : null,
      h("dt", { text: "Files" }), h("dd", {}, h("ul", { class: "files" }, d.files.map((f) =>
        h("li", {}, h("code", { text: f.filename }), " ", h("span", { class: "add", text: `+${f.additions}` }), " ", h("span", { class: "del", text: `−${f.deletions}` })))))),
    p.body ? h("figure", { class: "quote" }, h("figcaption", { text: "The author's description, as written on GitHub" }), h("blockquote", { text: p.body }))
      : h("p", { class: "note", text: "The author wrote no description." }),
  ];
}

function change({ f, hunk, hi, of }) {
  const out = [h("p", { class: "note", text: `${f.status} file, part ${hi + 1} of ${of}${hunk ? `: +${hunk.added} −${hunk.removed} lines` : ""}` })];
  if (!hunk) {
    out.push(h("p", { text: f.too_large ? "GitHub does not show this diff (too large or binary). Open it on GitHub." : "No line changes (a rename or mode change)." }));
  } else {
    out.push(h("div", { class: "diff", role: "region", "aria-label": `Diff of ${f.filename}`, tabindex: "0" },
      hunk.header ? h("div", { class: "hh", text: hunk.header }) : null,
      hunk.lines.map((l) => {
        const kind = l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : "ctx";
        return h("div", { class: `ln ${kind}` },
          h("span", { class: "sign", "aria-label": kind === "add" ? "added" : kind === "del" ? "removed" : null, text: kind === "ctx" ? " " : l[0] }),
          h("span", { class: "src", text: l.slice(1) || " " }));
      })));
  }
  if (f.url) out.push(h("p", { class: "note" }, link(f.url, "See the whole file on GitHub")));
  return out;
}

function tests(d) {
  const rows = d.recheck.config.required_checks.map((name) => {
    const run = d.checks.find((c) => c.name === name);
    const tone = !run ? "bad" : run.conclusion === "success" ? "ok" : run.conclusion ? "bad" : "warn";
    return h("li", { class: `check tone-${tone}` }, h("span", { class: "tag-dot", "aria-hidden": "true" }),
      h("strong", { text: name }), h("span", { text: !run ? "has not reported" : run.conclusion || run.status }),
      run && run.url ? link(run.url, "log") : null);
  });
  const others = d.checks.filter((c) => !c.required);
  return [
    h("p", { class: "lede", text: `The gateway requires these on commit ${short(d.pr.head_sha)}.` }),
    h("ul", { class: "checks" }, rows),
    others.length ? h("p", { class: "note", text: `Also ran, not required: ${others.map((c) => `${c.name} (${c.conclusion || c.status})`).join(", ")}.` }) : null,
  ];
}

function verdict(d) {
  const s = d.posted_status;
  const st = s ? s.state : "none";
  const r = d.recheck;
  return [
    h("div", { class: `stamp tone-${TONE[st]}`, text: VERDICT[st] }),
    s ? h("p", { class: "lede" }, "Posted by ", h("strong", { text: s.creator || "unknown" }), ` at ${when(s.created_at)}: “${s.description}”`)
      : h("p", { class: "lede", text: "The gateway has not posted a status on this commit yet, so GitHub will not allow a merge." }),
    r.reasons.length
      ? h("ul", { class: "reasons" }, r.reasons.map((x) => h("li", {},
        h("strong", { class: "r-title", text: x.title }), h("span", { text: x.action }),
        h("span", { class: "r-raw" }, h("code", { text: x.code }), ` ${x.message}`))))
      : h("p", { class: "all-met", text: "Every merge requirement is met." }),
    h("p", { class: `callout tone-${r.matches_posted ? "ok" : "bad"}` },
      `Re-checked just now with the gateway's own policy code on the same GitHub data: ${r.passed ? "it passes" : `it blocks, for ${plural(r.reasons.length, "reason")}`}. `,
      r.matches_posted ? "That matches the posted verdict." : "That does not match the posted verdict, so the gateway may need to re-run."),
    s && s.target_url ? h("p", { class: "note" }, link(s.target_url, "Open the gateway's job run on GitHub")) : null,
  ];
}

function audit(d) {
  const a = d.audit;
  return [chainCallout(a.chain), chainList(a.entries),
    a.branch_url ? h("p", { class: "note" }, link(a.branch_url, "See the gateway-audit branch on GitHub")) : null];
}

function chainCallout(chain) {
  return h("p", { class: `callout tone-${chain.ok ? "ok" : "bad"}`, text: chain.ok
    ? `Hash chain verified with the gateway's own code: all ${chain.records} records link and recompute (head ${short(chain.head)}).`
    : `Hash chain check failed: ${chain.problem}` });
}

// A record's fingerprint: a 5x5 mirrored pattern drawn from the first bytes of its SHA-256.
// Change one character of a record and its hash, so its fingerprint, changes completely.
function fingerprint(hash, size) {
  const hue = parseInt(hash.slice(0, 3), 16) % 360;
  const cells = [];
  for (let y = 0; y < 5; y++) for (let x = 0; x < 3; x++) {
    if (parseInt(hash[3 + y * 3 + x], 16) % 2 === 0) continue;
    for (const cx of new Set([x, 4 - x])) cells.push(svg("rect", { x: 1 + cx * 4, y: 1 + y * 4, width: 4, height: 4, rx: 1 }));
  }
  return svg("svg", { viewBox: "0 0 22 22", width: size, height: size, class: "fp", style: `--fp-hue:${hue}`, role: "img", "aria-label": `fingerprint of hash ${hash.slice(0, 10)}` },
    svg("rect", { x: 0, y: 0, width: 22, height: 22, rx: 5, class: "fp-bg" }), svg("g", { class: "fp-ink" }, cells));
}
function fingerprintChain(hashes, size) {
  return hashes.flatMap((hash, i) => [i ? h("span", { class: "fp-link", "aria-hidden": "true" }) : null, fingerprint(hash, size)]);
}

function chainList(entries) {
  if (!entries.length) return h("p", { text: "No decisions recorded yet." });
  return h("ol", { class: "chain" }, entries.map((e) => h("li", { class: `link tone-${e.passed ? "ok" : "bad"}` },
    fingerprint(e.hash, 40),
    h("div", {},
      h("div", { class: "link-head" }, tag(e.passed ? "Passed" : "Blocked", e.passed ? "ok" : "bad"), h("span", { text: `PR #${e.pr}, ${when(e.timestamp)}` })),
      h("div", { text: e.reasons && e.reasons.length ? e.reasons.map((x) => x.title).join("; ") : "All requirements met" }),
      e.approvals && e.approvals.length ? h("div", { text: `Approved by ${e.approvals.map((x) => `${x.reviewer} on ${short(x.commit_id)}`).join(", ")}` }) : null,
      h("div", { class: "hash" }, `Record ${e.position} · commit ${short(e.head_sha)} · hash `, h("code", { text: `${e.hash.slice(0, 10)}…` }),
        " · links to ", h("code", { text: `${e.prev_hash.slice(0, 10)}…` }))))));
}

function decision(d) {
  const p = d.pr;
  if (p.state === "closed") {
    return [h("p", { class: "lede", text: "This pull request is no longer open, so there is nothing left to decide. The other cards show what the gateway saw and recorded." }),
      h("p", {}, link(p.url, "Open the pull request", "btn ghost"))];
  }
  const n = d.files.reduce((sum, f) => sum + Math.max(1, f.hunks.length), 0);
  const items = [
    `I read all ${plural(n, "piece")} of the change.`,
    "The change does what the description says, and nothing else.",
    "The required tests passed on this commit.",
    p.author_is_bot ? "I am approving as a human, knowing an AI agent wrote this code." : "I am not the author of this change.",
  ];
  return [
    h("p", { class: "lede", text: "This app is read-only. You approve on GitHub, so the gateway re-runs and records your decision in the audit log, the same as any other review." }),
    h("ul", { class: "checklist" }, items.map((t) => h("li", {}, h("label", {}, h("input", { type: "checkbox" }), h("span", { text: t }))))),
    h("p", { class: "note", text: "These ticks are a personal checklist. They are not saved or sent anywhere." }),
    h("p", { class: "actions" }, link(p.review_url, "Review on GitHub", "btn"), link(p.url, "Open the pull request", "btn ghost")),
    h("p", { class: "note", text: "After you approve, reopen this pull request to see the new verdict and audit record." }),
  ];
}

// ---------------------------------------------------------------- whole audit log

async function showAudit() {
  setNav("audit");
  closeDrawer();
  state.cards = [];
  $("view").replaceChildren(h("p", { class: "loading", text: "Reading the audit branch…" }));
  try {
    const a = await api("/api/audit");
    showMode(a.meta);
    const passed = a.records.filter((r) => r.passed).length;
    hero("Audit log", `${plural(a.records.length, "decision")} recorded, every one hash-linked to the last.`, [
      { value: a.chain.ok ? "Intact" : "Broken", label: "hash chain", tone: a.chain.ok ? "ok" : "bad" },
      { value: a.records.length - passed, label: "blocked decisions", tone: "bad" },
      { value: passed, label: "passed decisions", tone: "ok" },
    ]);
    const entries = a.records.map((r, i) => ({ ...r, position: i + 1 })).reverse();
    $("view").replaceChildren(
      h("section", { class: "audit-page" },
        h("div", { class: "fp-wall", "aria-label": "Fingerprint of every record, oldest first" }, fingerprintChain(a.records.map((r) => r.hash), 34)),
        chainCallout(a.chain),
        h("p", { class: "note", text: "Newest first. Each fingerprint is drawn from that record's SHA-256 hash, so changing any record would change its fingerprint and break every link after it." }),
        chainList(entries)));
  } catch (err) {
    $("view").replaceChildren(h("p", { class: "error-box", text: `Could not load the audit log: ${err.message}` }));
  }
}

// ---------------------------------------------------------------- wiring

$("nav-board").addEventListener("click", showBoard);
$("nav-audit").addEventListener("click", showAudit);
$("home-link").addEventListener("click", (e) => { e.preventDefault(); showBoard(); });
$("drawer-close").addEventListener("click", closeDrawer);
$("scrim").addEventListener("click", closeDrawer);
$("drawer-prev").addEventListener("click", () => openDrawer(state.open - 1));
$("drawer-next").addEventListener("click", () => openDrawer(state.open + 1));
document.addEventListener("keydown", (e) => {
  if (state.open < 0 || e.target.matches("input, textarea")) return;
  if (e.key === "Escape") closeDrawer();
  if (e.key === "ArrowRight") openDrawer(state.open + 1);
  if (e.key === "ArrowLeft") openDrawer(state.open - 1);
  if (e.key === "Tab") { // keep focus inside the open drawer
    const f = [...$("drawer").querySelectorAll("button:not([disabled]), a, input, [tabindex]")];
    if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
    else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
  }
});
showBoard();
