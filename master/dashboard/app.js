"use strict";
// Dashboard of the hustlemaster: hustle cards, sorted active first and by weight. Data from /api/state.

const $ = (id) => document.getElementById(id);
const STATUS = { running: "running", waiting: "waiting", held: "held", blocked: "blocked", paused: "inactive", stopping: "finishing", done: "done" };
// hustle id -> card element. A card stays where it is in the DOM for good: moving an iframe reloads it, so the order
// on screen comes from CSS `order` alone.
const cards = new Map();
// subscription id -> { node, knobs }; signup id -> panel. Kept like the cards, so a field being typed in survives the poll.
const bubbles = new Map();
const signups = new Map();

// the login cookie expired or the token file was replaced: log in again and come back here
function toLogin() {
  location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search);
}

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (res.status === 401) {
    toLogin();
    return new Promise(() => {}); // nothing to render while the browser leaves
  }
  return res.json();
}

function graphUrl(id, mini) {
  const data = encodeURIComponent(`/api/hustles/${id}/graph.json`);
  return `/engine/?data=${data}${mini ? "&view=mini" : ""}`;
}

function card(hustle) {
  let node = cards.get(hustle.id);
  if (!node) {
    node = $("hustleCard").content.firstElementChild.cloneNode(true);
    node.querySelector(".active").addEventListener("change", (e) => api(`/api/hustles/${hustle.id}`, { active: e.target.checked }).then(render));
    node.querySelectorAll("[data-weight]").forEach((b) =>
      b.addEventListener("click", () => {
        const w = Number(node.dataset.weight) + Number(b.dataset.weight);
        if (w >= 1) api(`/api/hustles/${hustle.id}`, { weight: w }).then(render);
      })
    );
    node.querySelector(".switch").addEventListener("click", (e) => e.stopPropagation());
    node.querySelector(".weight").addEventListener("click", (e) => e.stopPropagation());
    node.querySelector(".pushNow").addEventListener("click", (e) => {
      e.stopPropagation();
      e.target.disabled = true;
      api(`/api/hustles/${hustle.id}/push`, {}).then(render).finally(() => (e.target.disabled = false));
    });
    node.querySelector(".retry").addEventListener("click", (e) => {
      e.stopPropagation();
      e.target.disabled = true;
      api(`/api/hustles/${hustle.id}/retry`, {}).then(render).finally(() => (e.target.disabled = false));
    });
    node.querySelector(".archive").addEventListener("click", (e) => {
      e.stopPropagation();
      if (confirm(`Archive ${node.dataset.title}? It is switched off and hidden; you find it under Archived to look at or bring back.`))
        api(`/api/hustles/${hustle.id}`, { archived: true }).then(render);
    });
    node.addEventListener("click", () => navigate(`/hustles/${hustle.id}`));
    cards.set(hustle.id, node);
    $("hustles").append(node);
  }
  // the preview reloads only when an increment changed state: reloading an iframe flickers
  if (node.dataset.graph !== hustle.graph_version) {
    node.dataset.graph = hustle.graph_version;
    const frame = node.querySelector(".preview iframe");
    // replace(), not src: a new src would add an entry to the browser history
    if (frame.contentWindow && frame.getAttribute("src")) frame.contentWindow.location.replace(graphUrl(hustle.id, true));
    else frame.src = graphUrl(hustle.id, true);
  }
  node.dataset.weight = hustle.weight;
  node.dataset.project = hustle.project;
  node.dataset.title = hustle.title;
  node.classList.toggle("inactive", !hustle.active);
  node.querySelector(".active").checked = hustle.active;
  node.querySelector(".w").textContent = `${hustle.weight} fr`;
  node.querySelector(".share").textContent = hustle.share ? `${hustle.points_in_use}/${hustle.share} pts` : "no share";
  const status = node.querySelector(".status");
  status.className = `status ${hustle.status}`;
  status.textContent = STATUS[hustle.status] || hustle.status;
  // held by the budget: say by what and until when, not just that it waits
  if (hustle.hold) status.textContent += ` · ${hustle.hold.reason} until ${hustle.hold.until}`;
  status.title = hustle.hold ? hustle.hold.detail : "";
  node.querySelector(".project").textContent = hustle.project;
  node.querySelector(".title").textContent = hustle.title;
  node.querySelector(".progress i").style.width = `${(100 * hustle.done) / hustle.total}%`;
  node.querySelector(".count").textContent = `${hustle.done} / ${hustle.total} increments`;
  pushLine(node.querySelector(".push"), hustle.push);
  const retry = node.querySelector(".retry");
  retry.hidden = !hustle.blocked;
  retry.textContent = hustle.blocked > 1 ? `Retry ${hustle.blocked} blocked` : "Retry blocked";
  const load = node.querySelector(".load");
  load.title = hustle.sessions.length
    ? hustle.sessions.map((s) => `${s.increment} · ${s.model} · ${s.points} pts`).join("\n")
    : "no session running";
  Load.update(hustle.id, load, hustle);
  return node;
}

// where the project's work leaves this machine (ADR 0016); hidden for projects that do not push
function pushLine(el, push) {
  el.hidden = !push;
  if (!push) return;
  const since = push.last_ok ? new Date(push.last_ok * 1000).toLocaleString() : "never";
  const where = push.mode === "main" ? "main" : "its branch";
  el.classList.toggle("failed", Boolean(push.error));
  const text = el.querySelector(".pushed");
  text.textContent = push.pending ? `not pushed to ${where} since ${since}` : `pushed to ${where} ${since}`;
  text.title = push.error ? `${push.remote}\n${push.error}` : push.remote;
}

function renderApprovals(list, hustles) {
  const title = new Map(hustles.map((c) => [c.id, `${c.project} · ${c.title}`]));
  $("approvals").hidden = list.length === 0;
  $("approvalList").replaceChildren(
    ...list.map((a) => {
      const li = document.createElement("li");
      const t = document.createElement("span");
      t.className = "t";
      t.textContent = `${title.get(a.hustle) || a.hustle}: ${a.text}`;
      li.append(t);
      for (const [cls, label] of [["yes", "Approve"], ["no", "Reject"]]) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = cls;
        b.textContent = label;
        b.addEventListener("click", () => api(`/api/approvals/${a.id}`, { decision: cls }).then(render));
        li.append(b);
      }
      return li;
    })
  );
}

function renderAutoApproved(list, hustles) {
  const title = new Map(hustles.map((c) => [c.id, `${c.project} · ${c.title}`]));
  $("autoApproved").hidden = list.length === 0;
  $("autoApprovedList").replaceChildren(
    ...list.map((a) => {
      const li = document.createElement("li");
      const t = document.createElement("span");
      t.className = "t";
      t.textContent = `${title.get(a.hustle) || a.hustle}: ${a.text}`;
      const when = document.createElement("span");
      when.className = "muted";
      when.textContent = a.when;
      li.append(t, when);
      const close = document.createElement("button");
      close.type = "button";
      close.className = "dismiss";
      close.textContent = "×";
      close.title = "dismiss";
      close.setAttribute("aria-label", "dismiss");
      close.addEventListener("click", () => api(`/api/approvals/${a.id}`, { decision: "dismiss" }).then(render));
      if (a.revocable) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "revoke";
        b.textContent = "Revoke";
        b.addEventListener("click", () => api(`/api/approvals/${a.id}`, { decision: "revoke" }).then(render));
        li.append(b);
      } else {
        li.classList.add("settled");
        li.title = "a later confirmation built on it";
      }
      li.append(close);
      return li;
    })
  );
}

// --- subscriptions (ADR 0017): a bubble each, with its core, points, thresholds and Fable switch ----------------

function bubble(sub) {
  let entry = bubbles.get(sub.id);
  if (!entry) {
    const node = $("subBubble").content.firstElementChild.cloneNode(true);
    const change = (changes) => api(`/api/subscriptions/${sub.id}`, changes).then(render);
    node.querySelectorAll("[data-points]").forEach((b) =>
      b.addEventListener("click", () => {
        const points = Number(node.dataset.points) + Number(b.dataset.points);
        if (points >= 1) change({ points });
      })
    );
    node.querySelector(".fable").addEventListener("change", (e) => change({ allow_fable: e.target.checked }));
    node.querySelector(".name").addEventListener("dblclick", () => {
      const name = prompt("Name of this subscription", node.dataset.name);
      if (name && name.trim()) change({ name: name.trim() });
    });
    node.querySelector(".signin").addEventListener("click", () => api(`/api/subscriptions/${sub.id}/signin`, {}).then(render));
    node.querySelector(".remove").addEventListener("click", () => {
      if (confirm(`Remove ${node.dataset.name}? Its running sessions finish, nothing new starts on it, then its token is deleted here. You can also revoke the token at claude.ai → Settings → Claude Code.`))
        api(`/api/subscriptions/${sub.id}/remove`, {}).then(render);
    });
    const core = node.querySelector(".sub-core");
    entry = { node, core, knobs: Thresholds.create(core, node.querySelector(".thresholdText"), change) };
    bubbles.set(sub.id, entry);
    $("subs").append(node);
  }
  const { node, core, knobs } = entry;
  node.dataset.points = sub.points;
  node.dataset.name = sub.name;
  node.className = `sub ${sub.state}`;
  node.querySelector(".name").textContent = sub.name;
  node.querySelector(".points").textContent = sub.points;
  node.querySelector(".burning").textContent = `${sub.points_in_use} of ${sub.points} points burning`;
  node.querySelector(".fable").checked = sub.allow_fable;
  node.querySelector(".signin").hidden = !(sub.state === "signed_out" || sub.expiring);
  node.querySelector(".remove").hidden = sub.state === "removing";
  const badges = [];
  if (sub.state === "signed_out") badges.push(["bad", "signed out", sub.signed_out]);
  if (sub.state === "removing") badges.push(["", "leaving", "nothing new starts; it goes once its sessions finish"]);
  if (sub.state === "resting") badges.push(["", "resting", "the 5h stop is at 0 %: nothing new starts here"]);
  if (sub.blocked_until) badges.push(["warn", `limit until ${sub.blocked_until}`, "a session was turned away by a usage limit"]);
  if (sub.expiring) badges.push(["warn", `token ends ${sub.expires}`, "sign in again before it ends"]);
  if (sub.same_account_as.length) badges.push(["warn", `same account as ${sub.same_account_as.join(", ")}?`, "its windows reset at the same minutes"]);
  node.querySelector(".badges").replaceChildren(
    ...badges.map(([cls, text, title]) => {
      const b = document.createElement("span");
      b.className = `badge ${cls}`;
      b.textContent = text;
      b.title = title || "";
      return b;
    })
  );
  core.querySelector(".core-pct").textContent = `${Math.round(sub.usage.session.percent)}%`;
  core.querySelector(".core-week").textContent = `week ${Math.round(sub.usage.week.percent)}%`;
  core.title = `${sub.name}\n5h session ${sub.usage.session.percent}%, resets ${sub.usage.session.resets}\nweek ${sub.usage.week.percent}%, resets ${sub.usage.week.resets}` +
    (sub.usage_screen_error ? `\nestimated only, the /usage screen was not read: ${sub.usage_screen_error}` : "");
  core.classList.toggle("estimated", Boolean(sub.usage_screen_error));
  knobs.update(sub.thresholds);
  return core;
}

function renderSubscriptions(state) {
  const seen = new Set(state.subscriptions.map((s) => s.id));
  for (const [id, entry] of bubbles) {
    if (!seen.has(id)) {
      entry.node.remove();
      bubbles.delete(id);
    }
  }
  const cores = new Map(state.subscriptions.map((sub, index) => {
    const core = bubble(sub);
    bubbles.get(sub.id).node.style.order = index;
    return [sub.id, core];
  }));
  $("subEmpty").hidden = state.subscriptions.length > 0 || state.signups.length > 0;
  const pool = state.subscriptions.filter((s) => s.state === "ok" || s.state === "resting").length;
  $("poolText").textContent = state.subscriptions.length > 1 ? `pool: ${state.points_in_use} of ${state.total_points} points burning on ${pool} subscriptions` : "";
  renderSignups(state.signups);
  return cores;
}

const SIGNUP_STATUS = { starting: "Starting the sign-in…", link: "", checking: "Checking the code…", done: "Signed in.", failed: "", cancelled: "Cancelled." };

function renderSignups(list) {
  const seen = new Set(list.map((s) => s.id));
  for (const [id, node] of signups) {
    if (!seen.has(id)) {
      node.remove();
      signups.delete(id);
    }
  }
  for (const s of list) {
    let node = signups.get(s.id);
    if (!node) {
      node = $("signupPanel").content.firstElementChild.cloneNode(true);
      node.querySelector(".signup-code").addEventListener("submit", (e) => {
        e.preventDefault();
        const input = node.querySelector(".signup-code input");
        api(`/api/signups/${s.id}`, { code: input.value.trim() }).then((res) => {
          if (res.error) node.querySelector(".signup-status").textContent = res.error;
          else render(res);
        });
      });
      node.querySelector(".signup-close").addEventListener("click", () => api(`/api/signups/${s.id}/cancel`, {}).then(render));
      signups.set(s.id, node);
      $("signups").append(node);
    }
    node.className = `signup ${s.state}`;
    node.querySelector(".signup-title").textContent = s.subscription ? `Sign ${s.name} in again` : `Add ${s.name}`;
    const link = node.querySelector(".signup-link");
    link.hidden = s.state !== "link";
    if (s.link) link.querySelector("a").href = s.link;
    node.querySelector(".signup-status").textContent = s.state === "failed" ? s.error : SIGNUP_STATUS[s.state];
    node.querySelector(".signup-close").textContent = ["done", "failed", "cancelled"].includes(s.state) ? "Close" : "Cancel";
  }
}

function renderSettings(settings) {
  const modes = $("autoApprove");
  if (modes.childElementCount === 0) {
    for (const mode of settings.auto_approve_modes) {
      const b = document.createElement("button");
      b.type = "button";
      b.setAttribute("role", "radio");
      b.dataset.mode = mode;
      b.textContent = mode;
      b.addEventListener("click", () => api("/api/settings", { auto_approve: mode }).then(render));
      modes.append(b);
    }
  }
  for (const b of modes.children) b.setAttribute("aria-checked", String(b.dataset.mode === settings.auto_approve));
  $("growth").hidden = settings.auto_approve !== "limited";
  $("growthValue").textContent = `${settings.auto_approve_growth} %`;
  $("growthValue").dataset.value = settings.auto_approve_growth;
}

// archived hustles: a quiet list under the cards; a click opens the graph, Restore brings it back inactive
function renderArchive(list) {
  $("archive").hidden = list.length === 0;
  $("archiveCount").textContent = `(${list.length})`;
  $("archiveList").replaceChildren(
    ...list.map((h) => {
      const li = document.createElement("li");
      const t = document.createElement("span");
      t.className = "t";
      t.textContent = `${h.project} · ${h.title}`;
      const count = document.createElement("span");
      count.className = "muted";
      count.textContent = `${h.done} / ${h.total} increments`;
      const restore = document.createElement("button");
      restore.type = "button";
      restore.textContent = "Restore";
      restore.addEventListener("click", (e) => {
        e.stopPropagation();
        api(`/api/hustles/${h.id}`, { archived: false }).then(render);
      });
      li.addEventListener("click", () => navigate(`/hustles/${h.id}`));
      li.append(t, count, restore);
      return li;
    })
  );
}

function render(state) {
  Load.global(state);
  const cores = renderSubscriptions(state);
  renderApprovals(state.approvals, state.hustles);
  renderAutoApproved(state.auto_approved, state.hustles);
  renderSettings(state.settings);
  // an archived hustle loses its card; a restored one gets a fresh one
  const shownIds = new Set(state.hustles.map((h) => h.id));
  for (const [id, node] of cards) {
    if (!shownIds.has(id)) {
      node.remove();
      cards.delete(id);
    }
  }
  state.hustles.forEach((hustle, index) => (card(hustle).style.order = index));
  renderArchive(state.archived);
  titles = new Map([...state.hustles, ...state.archived].map((c) => [c.id, `${c.project} · ${c.title}`]));
  route();
  Flow.update(state, cards, cores);
}

// --- routes: / is the list, /hustles/<id> the hustle's graph full screen --------------------------------

let titles = new Map();
let shown = null; // hustle id whose graph is open

function navigate(path) {
  history.pushState(null, "", path);
  route();
}

function route() {
  const match = location.pathname.match(/^\/hustles\/([\w-]+)$/);
  const id = match ? match[1] : null;
  $("overlay").hidden = !id;
  document.title = id ? `${titles.get(id) || id} · hustlebot` : "hustlebot";
  if (id) $("overlayTitle").textContent = titles.get(id) || id;
  if (id === shown) return;
  shown = id;
  // A fresh iframe each time: navigating an existing one would add entries to the browser history.
  $("overlayFrame").replaceWith(graphFrame(id));
}

function graphFrame(id) {
  const frame = document.createElement("iframe");
  frame.id = "overlayFrame";
  frame.title = "Hustle graph";
  if (!id) return frame;
  frame.src = graphUrl(id, false);
  // Escape inside the graph page (same origin) closes it too
  frame.addEventListener("load", () => frame.contentWindow.addEventListener("keydown", closeOnEscape));
  return frame;
}

function closeOnEscape(e) {
  if (e.key === "Escape" && shown) navigate("/");
}

window.addEventListener("popstate", route);
$("overlayClose").addEventListener("click", () => navigate("/"));
$("dismissAll").addEventListener("click", () => api("/api/approvals/dismiss", {}).then(render));
document.addEventListener("keydown", closeOnEscape);
$("addSubOpen").addEventListener("click", () => {
  $("addSub").hidden = false;
  $("addSubOpen").hidden = true;
  $("addSubName").focus();
});
const closeAdd = () => {
  $("addSub").hidden = true;
  $("addSubOpen").hidden = false;
  $("addSubName").value = "";
};
$("addSubCancel").addEventListener("click", closeAdd);
$("addSub").addEventListener("submit", (e) => {
  e.preventDefault();
  api("/api/subscriptions", { name: $("addSubName").value.trim() }).then((res) => {
    if (res.error) return alert(res.error);
    closeAdd();
    render(res);
  });
});
document.querySelectorAll("[data-growth]").forEach((b) =>
  b.addEventListener("click", () => {
    const growth = Number($("growthValue").dataset.value) + Number(b.dataset.growth);
    if (growth >= 0) api("/api/settings", { auto_approve_growth: growth }).then(render);
  })
);

const refresh = () => api("/api/state").then(render);
refresh();
setInterval(refresh, 1000);
