// Review desk front end. Every value shown comes from the local server's /api responses,
// which come from GitHub (live) or from a capture of GitHub responses (offline, bannered).
// Text from GitHub is always inserted with textContent, never as HTML.
"use strict";

const $ = (id) => document.getElementById(id);
const state = { boxes: [], index: 0, seen: new Set() };
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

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

const short = (sha) => (sha ? sha.slice(0, 7) : "unknown");
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
function when(iso) {
  if (!iso) return "unknown time";
  return new Date(iso).toLocaleString(undefined, {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
}
const VERDICT = { success: "Passed", failure: "Blocked", error: "Blocked", pending: "Pending", none: "No verdict" };
const TONE = { success: "ok", failure: "bad", error: "bad", pending: "warn", none: "warn" };
const link = (href, text, cls) => h("a", { href, target: "_blank", rel: "noopener", class: cls, text });

async function api(path) {
  const res = await fetch(path, { cache: "no-store" });
  const body = await res.json();
  if (!res.ok) throw new Error(body.error || `HTTP ${res.status}`);
  return body;
}

// ---------------------------------------------------------------- mode banner + queue

function showMode(meta) {
  const box = $("mode");
  box.replaceChildren();
  if (meta.mode === "offline") {
    box.className = "mode offline";
    box.append(`Offline capture: GitHub data recorded at ${when(meta.captured_at)}. This is not live.`);
  } else {
    box.className = "mode";
    box.append(h("span", { class: "dot", "aria-hidden": "true" }),
      `Live from GitHub, ${meta.repo}. Fetched ${when(meta.fetched_at)}.`,
      meta.authenticated ? "" : " Anonymous reads (rate limited).");
  }
  const c = meta.config;
  $("config").textContent =
    `Gateway policy, read from review-gateway.yml: ${c.min_approvals} human approval on the ` +
    `latest commit; required checks ${c.required_checks.join(", ")}; ` +
    `approvals by ${c.excluded_reviewers.join(", ")} never count.`;
}

function queueItem(pr) {
  const who = `${pr.author}${pr.author_is_bot ? " (bot)" : ""}`;
  const closed = pr.state === "closed";
  const tone = closed ? (pr.merged_at ? "ok" : "muted") : TONE[pr.gateway] || "warn";
  return h("button", {
    class: `q-item tone-${tone}`, type: "button", "data-pr": pr.number, onclick: () => openPR(pr.number),
  },
    h("span", { class: "q-state", text: closed ? (pr.merged_at ? `Merged ${when(pr.merged_at)}` : "Closed, not merged") : VERDICT[pr.gateway] || pr.gateway }),
    h("span", { class: "q-title", text: `#${pr.number} ${pr.title}` }),
    h("span", { class: "q-who", text: who }));
}

async function loadQueue() {
  try {
    const data = await api("/api/queue");
    showMode(data.meta);
    const q = $("queue");
    q.replaceChildren(h("h2", { class: "q-head", text: `Waiting for review (${data.prs.length})` }));
    if (!data.prs.length) q.append(h("p", { class: "muted", text: "No open pull requests are waiting." }));
    data.prs.forEach((pr) => q.append(queueItem(pr)));
    if (data.closed.length) {
      q.append(h("h2", { class: "q-head", text: "Recently closed" }));
      data.closed.forEach((pr) => q.append(queueItem(pr)));
    }
  } catch (err) {
    $("queue").replaceChildren(h("p", { class: "error-box", text: `Could not load pull requests: ${err.message}` }));
  }
}

function markQueue(number) {
  document.querySelectorAll(".q-item").forEach((b) =>
    b.setAttribute("aria-current", String(b.dataset.pr === String(number))));
}

// ---------------------------------------------------------------- one pull request

async function openPR(number) {
  markQueue(number);
  $("desk").replaceChildren(h("p", { class: "loading", text: `Loading pull request #${number}…` }));
  try {
    const d = await api(`/api/pr/${number}`);
    showMode(d.meta);
    renderDeck(d);
  } catch (err) {
    $("desk").replaceChildren(h("p", { class: "error-box", text: `Could not load #${number}: ${err.message}` }));
  }
}

function summary(d) {
  const st = d.posted_status ? d.posted_status.state : "none";
  const required = d.recheck.config.required_checks;
  const passed = required.filter((n) => d.checks.some((c) => c.name === n && c.conclusion === "success")).length;
  const approvalProblem = d.recheck.reasons.find((r) => ["NO_HUMAN_APPROVAL", "INSUFFICIENT_APPROVALS"].includes(r.code));
  return {
    st,
    tiles: [
      { tone: TONE[st], label: "Gateway", value: VERDICT[st] },
      { tone: approvalProblem ? "bad" : "ok", label: "Human approval", value: approvalProblem ? "Missing" : "Given" },
      { tone: passed === required.length ? "ok" : "bad", label: "Required tests", value: `${passed} of ${required.length} passed` },
      { tone: d.audit.chain.ok ? "ok" : "bad", label: "Audit chain", value: d.audit.chain.ok ? `Verified, ${d.audit.chain.records} records` : "Broken" },
    ],
    passed, required,
  };
}

function renderDeck(d) {
  const s = summary(d);
  const p = d.pr;
  state.boxes = buildBoxes(d, s);
  state.seen = new Set();
  state.index = 0;
  $("desk").replaceChildren(
    h("header", { class: "pr-head" },
      h("p", { class: "pr-meta" },
        p.author_is_bot ? h("span", { class: "chip chip-bot", text: "Written by an AI agent" }) : h("span", { class: "chip", text: "Written by a human" }),
        ` ${p.author} wants to merge ${p.head_ref} into ${p.base_ref}`),
      h("h2", { class: "pr-title", text: `#${p.number} ${p.title}` }),
      h("ul", { class: "tiles", "aria-label": "Review status at a glance" },
        s.tiles.map((t) => h("li", { class: `tile tone-${t.tone}` },
          h("span", { class: "tile-label", text: t.label }), h("span", { class: "tile-value", text: t.value })))),
      h("p", { class: "progress", id: "progress" })),
    h("ol", { class: "boxes", id: "boxes" }, state.boxes.map((b, i) => boxShell(b, i))),
  );
  open(0, false);
}

function boxShell(b, i) {
  return h("li", { class: `box tone-${b.tone}`, id: `box-${i}` },
    h("button", { class: "box-head", type: "button", "aria-expanded": "false", "aria-controls": `body-${i}`, onclick: () => open(i) },
      h("span", { class: "pip", "aria-hidden": "true" }),
      h("span", { class: "box-kind", text: b.kind }),
      h("span", { class: "box-sum", text: b.summary }),
      h("span", { class: "box-seen", text: "Read" })),
    h("div", { class: "box-body", id: `body-${i}`, hidden: "" }));
}

function open(i, scroll = true) {
  if (i < 0 || i >= state.boxes.length) return;
  if (state.index !== i) state.seen.add(state.index);
  state.index = i;
  state.boxes.forEach((b, n) => {
    const el = $(`box-${n}`);
    const isOpen = n === i;
    el.classList.toggle("is-open", isOpen);
    el.classList.toggle("is-seen", state.seen.has(n) && !isOpen);
    el.querySelector(".box-head").setAttribute("aria-expanded", String(isOpen));
    const body = el.querySelector(".box-body");
    body.hidden = !isOpen;
    if (isOpen) body.replaceChildren(...b.render(), boxFoot(n));
    else body.replaceChildren();
  });
  $("progress").textContent = `Box ${i + 1} of ${state.boxes.length}. ${state.seen.size} read so far (kept on this screen only).`;
  if (scroll) $(`box-${i}`).scrollIntoView({ block: "nearest", behavior: reduceMotion ? "auto" : "smooth" });
}

function boxFoot(n) {
  const last = n === state.boxes.length - 1;
  return h("div", { class: "box-foot" },
    h("button", { type: "button", class: "btn ghost", disabled: n === 0 ? "" : null, onclick: () => open(n - 1) }, "Back"),
    h("span", { class: "keys", text: "Left and right arrow keys also move between boxes" }),
    last ? null : h("button", { type: "button", class: "btn", onclick: () => open(n + 1) }, "Next box"));
}

function buildBoxes(d, s) {
  const p = d.pr;
  const boxes = [{
    kind: "Overview", tone: "info",
    summary: `+${p.additions} −${p.deletions} across ${plural(p.changed_files, "file")}`,
    render: () => overview(d),
  }];
  const parts = [];
  d.files.forEach((f) => {
    if (!f.hunks.length) parts.push({ f, hunk: null, hi: 0, of: 1 });
    f.hunks.forEach((hunk, hi) => parts.push({ f, hunk, hi, of: f.hunks.length }));
  });
  parts.forEach((c, i) => boxes.push({
    kind: `Change ${i + 1} of ${parts.length}`, tone: "info",
    summary: `${c.f.filename}${c.hunk ? `  +${c.hunk.added} −${c.hunk.removed}` : ""}`,
    render: () => change(c),
  }));
  boxes.push({
    kind: "Tests", tone: s.passed === s.required.length ? "ok" : "bad",
    summary: `${s.passed} of ${s.required.length} required suites passed on ${short(p.head_sha)}`,
    render: () => tests(d),
  });
  boxes.push({
    kind: "Gateway verdict", tone: TONE[s.st],
    summary: d.posted_status ? `${VERDICT[s.st]}: ${d.posted_status.description}` : "No verdict posted yet",
    render: () => verdict(d),
  });
  boxes.push({
    kind: "Audit trail", tone: d.audit.chain.ok ? "ok" : "bad",
    summary: `${plural(d.audit.entries.length, "recorded decision")}, chain ${d.audit.chain.ok ? "verified" : "broken"}`,
    render: () => audit(d),
  });
  boxes.push({
    kind: p.state === "closed" ? "Outcome" : "Your decision", tone: "info",
    summary: p.state === "closed" ? (p.merged_at ? `Merged ${when(p.merged_at)}` : "Closed without merging") : "Approve or request changes on GitHub",
    render: () => decision(d),
  });
  return boxes;
}

// ---------------------------------------------------------------- box contents

function overview(d) {
  const p = d.pr;
  return [
    h("dl", { class: "facts" },
      h("dt", { text: "Author" }), h("dd", { text: `${p.author}${p.author_is_bot ? " (bot account)" : ""}` }),
      h("dt", { text: "Opened" }), h("dd", { text: when(p.created_at) }),
      p.state === "closed" ? [h("dt", { text: "Outcome" }), h("dd", { text: p.merged_at ? `Merged ${when(p.merged_at)}${p.merged_by ? ` by ${p.merged_by}` : ""}` : "Closed without merging" })] : null,
      h("dt", { text: "Head commit" }), h("dd", {}, h("code", { text: short(p.head_sha) })),
      h("dt", { text: "Files" }), h("dd", {}, h("ul", { class: "files" },
        d.files.map((f) => h("li", {}, h("code", { text: f.filename }), " ",
          h("span", { class: "add", text: `+${f.additions}` }), " ", h("span", { class: "del", text: `−${f.deletions}` })))))),
    p.body
      ? h("figure", { class: "quote" }, h("figcaption", { text: "The author's description, as written on GitHub" }), h("blockquote", { text: p.body }))
      : h("p", { class: "note", text: "The author wrote no description." }),
  ];
}

function change({ f, hunk, hi, of }) {
  const out = [h("p", { class: "lede" },
    h("code", { class: "path", text: f.filename }), ` ${f.status}, part ${hi + 1} of ${of}`)];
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
  const required = d.recheck.config.required_checks;
  const rows = required.map((name) => {
    const run = d.checks.find((c) => c.name === name);
    const tone = !run ? "bad" : run.conclusion === "success" ? "ok" : run.conclusion ? "bad" : "warn";
    const text = !run ? "has not reported" : run.conclusion || run.status;
    return h("li", { class: `check tone-${tone}` }, h("span", { class: "pip", "aria-hidden": "true" }),
      h("strong", { text: name }), h("span", { text }), run && run.url ? link(run.url, "log") : null);
  });
  const others = d.checks.filter((c) => !c.required);
  return [
    h("p", { class: "lede", text: `Required by the gateway, on commit ${short(d.pr.head_sha)}. Results from older commits do not count.` }),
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
        h("strong", { class: "r-title", text: x.title }),
        h("span", { class: "r-do", text: x.action }),
        h("span", { class: "r-raw" }, h("code", { text: x.code }), ` ${x.message}`))))
      : h("p", { class: "all-met", text: "Every merge requirement is met." }),
    h("p", { class: `crosscheck tone-${r.matches_posted ? "ok" : "bad"}` },
      h("span", { class: "pip", "aria-hidden": "true" }),
      `Re-checked just now with the gateway's own policy code on the same GitHub data: ${r.passed ? "it passes" : `it blocks, for ${plural(r.reasons.length, "reason")}`}. `,
      r.matches_posted ? "That matches the posted verdict." : "That does not match the posted verdict, so the gateway may need to re-run."),
    s && s.target_url ? h("p", { class: "note" }, link(s.target_url, "Open the gateway's job run on GitHub")) : null,
  ];
}

function audit(d) {
  const a = d.audit;
  return [
    chainBanner(a.chain),
    chainList(a.entries),
    a.branch_url ? h("p", { class: "note" }, link(a.branch_url, "See the gateway-audit branch on GitHub")) : null,
  ];
}

function chainBanner(chain) {
  return h("p", { class: `crosscheck tone-${chain.ok ? "ok" : "bad"}` }, h("span", { class: "pip", "aria-hidden": "true" }),
    chain.ok
      ? `Hash chain verified with the gateway's own code: all ${chain.records} records link and recompute (head ${short(chain.head)}).`
      : `Hash chain check failed: ${chain.problem}`);
}

function chainList(entries) {
  if (!entries.length) return h("p", { text: "No decisions recorded yet." });
  return h("ol", { class: "chain" }, entries.map((e) => h("li", { class: `link tone-${e.passed ? "ok" : "bad"}` },
    h("div", { class: "link-head" },
      h("strong", { text: e.passed ? "Passed" : "Blocked" }),
      h("span", { text: `PR #${e.pr}, ${when(e.timestamp)}` })),
    h("div", { text: e.reasons && e.reasons.length ? e.reasons.map((x) => x.title).join("; ") : "All requirements met" }),
    e.approvals && e.approvals.length ? h("div", { text: `Approved by ${e.approvals.map((x) => `${x.reviewer} on ${short(x.commit_id)}`).join(", ")}` }) : null,
    h("div", { class: "hash" },
      `record ${e.position}, commit ${short(e.head_sha)}, hash `, h("code", { text: `${e.hash.slice(0, 10)}…` }),
      " links to ", h("code", { text: `${e.prev_hash.slice(0, 10)}…` })))));
}

function decision(d) {
  const p = d.pr;
  if (p.state === "closed") {
    return [
      h("p", { class: "lede", text: "This pull request is no longer open, so there is nothing left to decide. The boxes above show what the gateway saw and recorded." }),
      h("p", {}, link(p.url, "Open the pull request", "btn ghost")),
    ];
  }
  const n = d.files.reduce((sum, f) => sum + Math.max(1, f.hunks.length), 0);
  const items = [
    `I read all ${plural(n, "change")}.`,
    "The change does what the description says, and nothing else.",
    "The required tests passed on this commit.",
    p.author_is_bot ? "I am approving as a human, knowing an AI agent wrote this code." : "I am not the author of this change.",
  ];
  return [
    h("p", { class: "lede", text: "This app is read-only. You approve on GitHub, so the gateway re-runs and records your decision in the audit log, the same as any other review." }),
    h("ul", { class: "checklist" }, items.map((t) => h("li", {}, h("label", {}, h("input", { type: "checkbox" }), h("span", { text: t }))))),
    h("p", { class: "note", text: "These ticks are a personal checklist. They are not saved or sent anywhere." }),
    h("p", { class: "actions" }, link(p.review_url, "Review on GitHub", "btn"), link(p.url, "Open the pull request", "btn ghost")),
    h("p", { class: "note", text: "After you approve, reload this pull request to see the new verdict and audit record." }),
  ];
}

// ---------------------------------------------------------------- whole audit log

async function openAudit() {
  markQueue(null);
  try {
    const a = await api("/api/audit");
    showMode(a.meta);
    state.boxes = [];
    const entries = a.records.map((r, i) => ({ ...r, position: i + 1 }));
    $("desk").replaceChildren(
      h("header", { class: "pr-head" },
        h("p", { class: "pr-meta", text: "gateway-audit branch, oldest first" }),
        h("h2", { class: "pr-title", text: `Audit log: ${plural(a.records.length, "decision")}` })),
      h("section", { class: "box is-open tone-info" }, h("div", { class: "box-body" }, chainBanner(a.chain), chainList(entries))));
  } catch (err) {
    $("desk").replaceChildren(h("p", { class: "error-box", text: `Could not load the audit log: ${err.message}` }));
  }
}

$("audit-btn").addEventListener("click", openAudit);
document.addEventListener("keydown", (e) => {
  if (!state.boxes.length || e.target.matches("input, textarea") || e.altKey || e.ctrlKey || e.metaKey) return;
  if (e.key === "ArrowRight" || e.key === "j") { e.preventDefault(); open(state.index + 1); }
  if (e.key === "ArrowLeft" || e.key === "k") { e.preventDefault(); open(state.index - 1); }
});
loadQueue();
