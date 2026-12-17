// Review desk front end. Every value shown comes from the local server's /api responses,
// which come from GitHub (live) or from a capture of GitHub responses (offline, bannered).
// Text from GitHub is always inserted with textContent, never as HTML.
"use strict";

const $ = (id) => document.getElementById(id);
const state = { cards: [], index: 0, current: null };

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
function when(iso) {
  if (!iso) return "unknown time";
  return new Date(iso).toLocaleString(undefined, {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
}
const VERDICT = { success: "PASSED", failure: "BLOCKED", error: "BLOCKED", pending: "PENDING", none: "NO VERDICT" };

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
    `Gateway policy (read from review-gateway.yml): ${c.min_approvals} human approval on the ` +
    `latest commit; required checks ${c.required_checks.join(", ")}; ` +
    `approvals by ${c.excluded_reviewers.join(", ")} never count.`;
}

async function loadQueue() {
  try {
    const data = await api("/api/queue");
    showMode(data.meta);
    const q = $("queue");
    q.replaceChildren();
    if (!data.prs.length) q.append(h("p", { class: "muted", text: "No open pull requests are waiting for review." }));
    const item = (pr) =>
      h("button", {
        class: `q-item ${pr.gateway}${pr.state === "closed" ? " closed" : ""}`, type: "button", "data-pr": pr.number,
        onclick: () => openPR(pr.number),
      },
        h("span", { class: "t", text: `#${pr.number} ${pr.title}` }),
        h("span", { class: "s", text: pr.state === "closed"
          ? `${pr.merged_at ? `Merged ${when(pr.merged_at)}` : "Closed without merging"} · ${pr.author}${pr.author_is_bot ? " (bot)" : ""}`
          : `${VERDICT[pr.gateway] || pr.gateway} · ${pr.author}${pr.author_is_bot ? " (bot)" : ""}` }),
      );
    data.prs.forEach((pr) => q.append(item(pr)));
    if (data.closed.length) {
      q.append(h("h2", { class: "q-head", text: "Recently closed" }));
      data.closed.forEach((pr) => q.append(item(pr)));
    }
  } catch (err) {
    $("queue").replaceChildren(h("p", { class: "error-box", text: `Could not load pull requests: ${err.message}` }));
  }
}

// ---------------------------------------------------------------- deck

async function openPR(number) {
  document.querySelectorAll(".q-item").forEach((b) =>
    b.setAttribute("aria-current", String(b.dataset.pr === String(number))));
  $("card").replaceChildren(h("div", { class: "card-empty" }, h("p", { text: `Loading pull request #${number}…` })));
  try {
    const deck = await api(`/api/pr/${number}`);
    showMode(deck.meta);
    state.current = deck;
    state.cards = buildCards(deck);
    $("deck-head").replaceChildren(
      h("h2", { text: `#${deck.pr.number} ${deck.pr.title}` }),
      h("p", { text: `${deck.pr.head_ref} into ${deck.pr.base_ref}, head commit ${short(deck.pr.head_sha)}` }),
    );
    show(0);
  } catch (err) {
    $("card").replaceChildren(h("p", { class: "error-box", text: `Could not load #${number}: ${err.message}` }));
  }
}

function buildCards(d) {
  const cards = [{ label: "Overview", render: () => overviewCard(d) }];
  const hunks = [];
  d.files.forEach((f, fi) => {
    if (!f.hunks.length) hunks.push({ f, fi, hunk: null, hi: 0, of: 1 });
    f.hunks.forEach((hunk, hi) => hunks.push({ f, fi, hunk, hi, of: f.hunks.length }));
  });
  hunks.forEach((c, i) =>
    cards.push({ label: `Change ${i + 1}`, render: () => changeCard(d, c, i + 1, hunks.length) }));
  cards.push({ label: "Tests", render: () => testsCard(d) });
  cards.push({ label: "Gateway verdict", render: () => verdictCard(d) });
  cards.push({ label: "Audit trail", render: () => auditCard(d) });
  cards.push({ label: d.pr.state === "closed" ? "Outcome" : "Your decision", render: () => decisionCard(d) });
  return cards;
}

function show(i) {
  state.index = Math.max(0, Math.min(i, state.cards.length - 1));
  const card = $("card");
  card.replaceChildren(...state.cards[state.index].render());
  card.classList.remove("turn"); void card.offsetWidth; card.classList.add("turn");
  card.scrollTop = 0;
  $("prev").disabled = state.index === 0;
  $("next").disabled = state.index === state.cards.length - 1;
  $("steps").replaceChildren(...state.cards.map((c, n) => h("li", {},
    h("button", { type: "button", "aria-current": String(n === state.index), onclick: () => show(n) }, c.label))));
}

const kind = (text) => h("p", { class: "kind", text });

function overviewCard(d) {
  const p = d.pr;
  return [
    kind(`Card 1 of ${state.cards.length || "…"}: what is being asked`),
    h("h3", { text: p.title }),
    h("dl", { class: "facts" },
      h("dt", { text: "Author" }), h("dd", {}, p.author, p.author_is_bot ? h("span", { class: "tag bot", text: "bot / AI agent" }) : h("span", { class: "tag", text: "human" })),
      h("dt", { text: "Size" }), h("dd", {}, h("span", { class: "plus", text: `+${p.additions}` }), " ", h("span", { class: "minus", text: `−${p.deletions}` }), ` across ${p.changed_files} files`),
      h("dt", { text: "Opened" }), h("dd", { text: when(p.created_at) }),
      p.state === "closed" ? [h("dt", { text: "Outcome" }), h("dd", { text: p.merged_at ? `Merged ${when(p.merged_at)}${p.merged_by ? ` by ${p.merged_by}` : ""}` : "Closed without merging" })] : null,
      h("dt", { text: "Files" }), h("dd", {}, h("ul", { style: "margin:0;padding-left:1.1rem" },
        d.files.map((f) => h("li", {}, h("span", { class: "code", text: f.filename }), ` ${f.status}`))))),
    p.body ? h("div", {}, h("p", { class: "note", text: "The author's description, as written on GitHub:" }), h("div", { class: "body-text", text: p.body })) : h("p", { class: "note", text: "The author wrote no description." }),
  ];
}

function changeCard(d, c, n, total) {
  const { f, hunk, hi, of } = c;
  const out = [
    kind(`Change ${n} of ${total}`),
    h("h3", {}, h("span", { class: "code", style: "font-size:1.1rem", text: f.filename })),
    h("p", { class: "lede" }, `${f.status} file, part ${hi + 1} of ${of}. `,
      hunk ? [h("span", { class: "plus", text: `+${hunk.added}` }), " ", h("span", { class: "minus", text: `−${hunk.removed}` }), " lines in this part."] : ""),
  ];
  if (!hunk) {
    out.push(h("p", { text: f.too_large ? "GitHub does not show this diff (too large or binary). Open it on GitHub." : "No line changes (rename or mode change)." }));
  } else {
    out.push(h("div", { class: "diff", role: "region", "aria-label": `Diff of ${f.filename}` },
      hunk.header ? h("div", { class: "hh", text: hunk.header }) : null,
      hunk.lines.map((l) => h("div", { class: "ln" + (l.startsWith("+") ? " add" : l.startsWith("-") ? " del" : ""), text: l || " " }))));
  }
  if (f.url) out.push(h("p", { class: "note" }, h("a", { href: f.url, target: "_blank", rel: "noopener", text: "See the whole file on GitHub" })));
  return out;
}

function testsCard(d) {
  const req = d.checks.filter((c) => c.required);
  const missing = d.recheck.config.required_checks.filter((n) => !d.checks.some((c) => c.name === n));
  const row = (c) => {
    const ok = c.conclusion === "success";
    const bad = c.conclusion && !ok;
    return h("li", {},
      h("span", { class: `mark ${ok ? "ok" : bad ? "bad" : "wait"}`, "aria-hidden": "true", text: ok ? "✓" : bad ? "✗" : "…" }),
      h("span", {}, h("strong", { text: c.name }), ` ${c.conclusion || c.status}`, c.required ? h("span", { class: "tag", text: "required" }) : ""));
  };
  return [
    kind("Tests on this exact commit"),
    h("h3", { text: req.every((c) => c.conclusion === "success") && !missing.length ? "All required test suites passed" : "Some required test suites have not passed" }),
    h("p", { class: "lede", text: `Results from GitHub Actions on commit ${short(d.pr.head_sha)}. The gateway only counts tests that ran on this commit.` }),
    h("ul", { class: "checks" }, d.checks.map(row), missing.map((n) => h("li", {}, h("span", { class: "mark bad", text: "✗" }), h("span", {}, h("strong", { text: n }), " has not reported", h("span", { class: "tag", text: "required" }))))),
  ];
}

function verdictCard(d) {
  const s = d.posted_status;
  const st = s ? s.state : "none";
  const r = d.recheck;
  return [
    kind("What review-gateway decided"),
    h("div", { class: `stamp ${st}`, text: VERDICT[st] || st }),
    s ? h("p", { class: "lede" }, "Posted on GitHub by ", h("strong", { text: s.creator || "unknown" }), ` at ${when(s.created_at)}: “${s.description}”`)
      : h("p", { class: "lede", text: "The gateway has not posted a status on this commit yet, so GitHub will not allow a merge." }),
    s && s.target_url ? h("p", {}, h("a", { href: s.target_url, target: "_blank", rel: "noopener", text: "Open the gateway's job run on GitHub" })) : null,
    h("p", { class: "note", text: `Checked again just now with the gateway's own policy code on the same GitHub data: ${r.passed ? "it would pass" : `it would block, for ${r.reasons.length} reason${r.reasons.length === 1 ? "" : "s"}`}. ${r.matches_posted ? "That matches the posted verdict." : "That does NOT match the posted verdict; the gateway may need to re-run."}` }),
    r.reasons.length ? h("ul", { class: "reasons" }, r.reasons.map((x) => h("li", {},
      h("span", { class: "rt", text: x.title }),
      h("span", { class: "rm" }, h("span", { class: "code", text: x.code }), " ", x.message),
      h("span", { class: "ra", text: `What to do: ${x.action}` })))) : h("p", { text: "Every merge requirement is met." }),
  ];
}

function auditCard(d) {
  const a = d.audit;
  return [
    kind("Tamper-evident audit trail"),
    h("h3", { text: `${a.entries.length} recorded decision${a.entries.length === 1 ? "" : "s"} for this pull request` }),
    h("p", { class: `verify ${a.chain.ok ? "good" : "badv"}`, text: a.chain.ok
      ? `Hash chain verified: all ${a.chain.records} records on the gateway-audit branch link and recompute (head ${short(a.chain.head)}).`
      : `Hash chain check failed: ${a.chain.problem}` }),
    chainList(a.entries),
    a.branch_url ? h("p", { class: "note" }, h("a", { href: a.branch_url, target: "_blank", rel: "noopener", text: "See the gateway-audit branch on GitHub" })) : null,
  ];
}

function chainList(entries) {
  if (!entries.length) return h("p", { text: "No decisions recorded yet." });
  return h("ol", { class: "chain" }, entries.map((e) => h("li", { class: e.passed ? "pass" : "" },
    h("strong", { text: `${e.passed ? "Passed" : "Blocked"} · PR #${e.pr} · ${when(e.timestamp)}` }),
    h("div", { text: e.reasons && e.reasons.length ? e.reasons.map((x) => x.title).join("; ") : "All requirements met" }),
    e.approvals && e.approvals.length ? h("div", { text: `Approved by ${e.approvals.map((x) => `${x.reviewer} on ${short(x.commit_id)}`).join(", ")}` }) : null,
    h("div", { class: "h", text: `record ${e.position} · commit ${short(e.head_sha)} · hash ${e.hash.slice(0, 12)}… · links to ${e.prev_hash.slice(0, 12)}…` }))));
}

function decisionCard(d) {
  const p = d.pr;
  const bot = p.author_is_bot;
  const items = [
    `I read all ${d.files.reduce((n, f) => n + Math.max(1, f.hunks.length), 0)} change cards.`,
    "The change does what the description says, and nothing else.",
    "The required tests passed on this commit.",
    bot ? "I am approving as a human, knowing this code was written by an AI agent." : "I am not the author of this change.",
  ];
  if (p.state === "closed") {
    return [kind("Outcome"),
      h("h3", { text: p.merged_at ? `Merged ${when(p.merged_at)}${p.merged_by ? ` by ${p.merged_by}` : ""}` : "Closed without merging" }),
      h("p", { class: "lede", text: "This pull request is no longer open, so there is nothing left to decide. The cards before this one show what the gateway saw and recorded." }),
      h("p", {}, h("a", { class: "cta secondary", href: p.url, target: "_blank", rel: "noopener", text: "Open the pull request" }))];
  }
  return [
    kind("Your decision"),
    h("h3", { text: "Approve or request changes on GitHub" }),
    h("p", { class: "lede", text: "This app is read-only. Your approval is made on GitHub, so the gateway re-runs and records it in the audit log, exactly as for any other review." }),
    h("ul", { class: "checklist" }, items.map((t) => h("li", {}, h("label", {}, h("input", { type: "checkbox" }), t)))),
    h("p", { class: "note", text: "These ticks are a personal checklist. They are not saved or sent anywhere." }),
    h("p", {},
      h("a", { class: "cta", href: p.review_url, target: "_blank", rel: "noopener", text: "Review on GitHub" }),
      h("a", { class: "cta secondary", href: p.url, target: "_blank", rel: "noopener", text: "Open the pull request" })),
    h("p", { class: "note", text: "After you approve, come back and reload this pull request to see the new verdict and audit record." }),
  ];
}

// ---------------------------------------------------------------- whole audit log

async function openAudit() {
  document.querySelectorAll(".q-item").forEach((b) => b.setAttribute("aria-current", "false"));
  try {
    const a = await api("/api/audit");
    showMode(a.meta);
    const entries = a.records.map((r, i) => ({
      ...r, position: i + 1,
      reasons: r.reasons,
    }));
    $("deck-head").replaceChildren(h("h2", { text: "Audit log, gateway-audit branch" }),
      h("p", { text: "Every decision the gateway has recorded, oldest first." }));
    state.cards = [{ label: "Audit log", render: () => [
      kind("Every recorded decision"),
      h("h3", { text: `${a.records.length} decisions` }),
      h("p", { class: `verify ${a.chain.ok ? "good" : "badv"}`, text: a.chain.ok
        ? `Hash chain verified with the gateway's own code: ${a.chain.records} records, head ${short(a.chain.head)}.`
        : `Hash chain check failed: ${a.chain.problem}` }),
      chainList(entries),
    ] }];
    show(0);
  } catch (err) {
    $("card").replaceChildren(h("p", { class: "error-box", text: `Could not load the audit log: ${err.message}` }));
  }
}

$("prev").addEventListener("click", () => show(state.index - 1));
$("next").addEventListener("click", () => show(state.index + 1));
$("audit-btn").addEventListener("click", openAudit);
document.addEventListener("keydown", (e) => {
  if (!state.cards.length || e.target.matches("input, textarea")) return;
  if (e.key === "ArrowRight") show(state.index + 1);
  if (e.key === "ArrowLeft") show(state.index - 1);
});
loadQueue();
