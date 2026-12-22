const listEl = document.querySelector("#list");
const emptyEl = document.querySelector("#empty");
const countEl = document.querySelector("#count");
const activityEl = document.querySelector("#activity");
const bannerEl = document.querySelector("#banner");
const emailsEl = document.querySelector("#emails");

const STATUS = {
  idle: "Not checked",
  queued: "Queued",
  running: "Working",
  ok: "Ready",
  failed: "Failed",
  done: "Done",
  off: "Off",
  error: "Error",
};

function banner(text) {
  if (!text) {
    bannerEl.hidden = true;
    bannerEl.textContent = "";
    return;
  }
  bannerEl.hidden = false;
  bannerEl.textContent = text;
}

function pill(status) {
  const el = document.createElement("span");
  el.className = `pill ${status || "idle"}`;
  el.textContent = STATUS[status] || status || "Off";
  return el;
}

function reasonEl() {
  const el = document.createElement("p");
  el.className = "reason";
  return el;
}

function when(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(date);
}

function authReady(profile) {
  return profile.auth_status === "ok";
}

function authBusy(profile) {
  return profile.auth_status === "running" || profile.auth_status === "queued";
}

function likesBusy(profile) {
  return profile.likes_status === "running" || profile.likes_status === "queued";
}

function jobBusy(profile) {
  return authBusy(profile) || likesBusy(profile);
}

async function send(url, options) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || "Request failed.");
  }
  return data;
}

function accountState(profile) {
  const expiredAt = profile.token_expired_at || "";
  const refreshing = Boolean(profile.token_refresh_at) || (expiredAt && (profile.auth_status === "queued" || profile.auth_status === "running"));
  if (refreshing) return { key: "run", label: "Refreshing" };
  if (expiredAt || profile.account_status === "blocked") return { key: "bad", label: "Blocked" };
  if (profile.account_status === "inactive") return { key: "bad", label: "Inactive" };
  if (profile.auth_status === "ok") return { key: "ok", label: "Active" };
  if (profile.auth_status === "failed") return { key: "bad", label: "Failed" };
  if (profile.auth_status === "queued" || profile.auth_status === "running") return { key: "run", label: "Working" };
  return { key: "idle", label: "No token" };
}

function render(state) {
  const activity = state.activity || "Idle";
  activityEl.querySelector(".activity-text").textContent = activity;
  activityEl.classList.toggle("is-busy", activity !== "Idle");
  const profiles = state.profiles || [];
  countEl.textContent = `${profiles.length} profile${profiles.length === 1 ? "" : "s"}`;
  emptyEl.hidden = profiles.length > 0;
  const existing = new Map(
    [...listEl.querySelectorAll(".card")].map((card) => [card.dataset.id, card])
  );
  const seen = new Set();
  for (const profile of profiles) {
    seen.add(profile.id);
    const card = existing.get(profile.id) || buildCard(profile);
    if (!card.isConnected) listEl.appendChild(card);
    updateCard(card, profile);
  }
  for (const [id, card] of existing) {
    if (!seen.has(id)) card.remove();
  }
}

function buildCard(profile) {
  const card = document.createElement("article");
  card.className = "card";
  card.dataset.id = profile.id;

  const head = document.createElement("div");
  head.className = "card-head";
  const titleWrap = document.createElement("div");
  titleWrap.className = "identity";
  const email = document.createElement("h2");
  email.className = "email";
  const meta = document.createElement("p");
  meta.className = "meta";
  const badge = document.createElement("span");
  badge.className = "account-badge";
  titleWrap.append(email, meta, badge);
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "danger remove";
  remove.textContent = "Remove";
  remove.addEventListener("click", () => removeAccount(profile.id, remove));
  const stats = document.createElement("div");
  stats.className = "card-stats";
  stats.append(
    statBlock("match-number", "Total matches", "match-when"),
    statBlock("finished-number", "Finished", "finished-when"),
  );
  head.append(titleWrap, stats, remove);

  const tools = document.createElement("div");
  tools.className = "card-tools";
  const nameLabel = document.createElement("label");
  nameLabel.className = "field";
  nameLabel.append("MoreLogin name");
  const nameInput = document.createElement("input");
  nameInput.type = "text";
  nameInput.className = "profile-name";
  nameInput.placeholder = "Same as the label, unless the phone has another name";
  nameInput.addEventListener("change", () => saveName(profile.id, nameInput));
  nameLabel.append(nameInput);
  tools.append(nameLabel);

  const parts = document.createElement("div");
  parts.className = "parts";
  parts.append(authPart(), likesPart(profile.id), chatPart(profile.id));
  card.append(head, tools, parts);
  return card;
}

function authPart() {
  const section = document.createElement("section");
  section.className = "part auth-part";
  const top = document.createElement("div");
  top.className = "part-top";
  const heading = document.createElement("h3");
  heading.textContent = "Auth token";
  const status = document.createElement("div");
  status.className = "status";
  top.append(heading, status);
  const actions = document.createElement("div");
  actions.className = "part-actions";
  const button = document.createElement("button");
  button.type = "button";
  button.className = "primary auth-btn";
  button.textContent = "Get token";
  actions.append(button);
  section.append(top, reasonEl(), timeEl("auth-when"), actions);
  return section;
}

function likesPart(id) {
  const section = document.createElement("section");
  section.className = "part likes-part";
  const top = document.createElement("div");
  top.className = "part-top";
  const heading = document.createElement("h3");
  heading.textContent = "Likes";
  const status = document.createElement("div");
  status.className = "status";
  top.append(heading, status);
  const actions = document.createElement("div");
  actions.className = "part-actions";
  const input = document.createElement("input");
  input.type = "number";
  input.min = "1";
  input.max = "2000";
  input.className = "likes-input";
  input.addEventListener("change", () => saveLikesTarget(id, input));
  const button = document.createElement("button");
  button.type = "button";
  button.className = "primary likes-btn";
  button.textContent = "Send likes";
  const stop = document.createElement("button");
  stop.type = "button";
  stop.className = "secondary likes-stop";
  stop.textContent = "Stop";
  actions.append(input, button, stop);
  const hint = document.createElement("p");
  hint.className = "hint";
  hint.textContent = "Dislikes people already on the blacklist.";
  section.append(top, reasonEl(), timeEl("likes-when"), hint, actions);
  return section;
}

function chatPart(id) {
  const section = document.createElement("section");
  section.className = "part chat-part";
  const top = document.createElement("div");
  top.className = "part-top";
  const heading = document.createElement("h3");
  heading.textContent = "AI chat";
  const status = document.createElement("div");
  status.className = "status";
  top.append(heading, status);
  const actions = document.createElement("div");
  actions.className = "part-actions";
  const start = document.createElement("button");
  start.type = "button";
  start.className = "primary chat-start";
  start.textContent = "Start";
  const stop = document.createElement("button");
  stop.type = "button";
  stop.className = "secondary chat-stop";
  stop.textContent = "Stop";
  actions.append(start, stop);
  const hint = document.createElement("p");
  hint.className = "hint";
  hint.textContent = "Replies only when their message is the latest.";
  section.append(top, reasonEl(), timeEl("chat-when"), hint, actions);
  section.querySelector(".chat-start").addEventListener("click", () => postAction(id, "chat/start", start));
  section.querySelector(".chat-stop").addEventListener("click", () => postAction(id, "chat/stop", stop));
  return section;
}

function statBlock(numberClass, labelText, whenClass) {
  const block = document.createElement("div");
  block.className = "match-count";
  const number = document.createElement("span");
  number.className = numberClass;
  number.textContent = "—";
  const label = document.createElement("span");
  label.className = "match-label";
  label.textContent = labelText;
  const updated = document.createElement("p");
  updated.className = `when ${whenClass}`;
  block.append(number, label, updated);
  return block;
}

function timeEl(className) {
  const el = document.createElement("p");
  el.className = `when ${className}`;
  return el;
}

function updateCard(card, profile) {
  card.querySelector(".email").textContent = profile.email;
  const phone = profile.phone_id ? `Phone ${profile.phone_id}` : "No phone linked yet";
  card.querySelector(".meta").textContent = phone;
  const health = accountState(profile);
  card.classList.remove("is-ok", "is-bad", "is-run", "is-idle");
  card.classList.add(`is-${health.key}`);
  const badge = card.querySelector(".account-badge");
  badge.className = `account-badge ${health.key}`;
  badge.textContent = health.label;

  const matchNumber = card.querySelector(".match-number");
  const matchWhen = card.querySelector(".match-when");
  const finishedNumber = card.querySelector(".finished-number");
  const finishedWhen = card.querySelector(".finished-when");
  const finished = Number(profile.finished_count);
  finishedNumber.textContent = Number.isFinite(finished) ? String(finished) : "0";
  finishedWhen.textContent = "Led to fastverliebt.de";
  const expiredAt = profile.token_expired_at || "";
  const inactive = profile.account_status === "inactive" || profile.account_status === "blocked";
  const total = profile.match_total == null ? profile.match_count : profile.match_total;
  matchNumber.textContent = total == null ? "—" : String(total);
  if (profile.token_refresh_at) {
    matchWhen.textContent = "Waiting to refresh the token";
  } else if (expiredAt && (profile.auth_status === "queued" || profile.auth_status === "running")) {
    matchWhen.textContent = "Refreshing the token";
  } else if (expiredAt) {
    matchWhen.textContent = `Blocked ${when(expiredAt)}`;
  } else if (inactive) {
    const since = when(profile.inactive_at);
    matchWhen.textContent = since
      ? `Since ${since}`
      : (profile.match_count_reason || "LoveScout did not accept this profile.");
  } else if (profile.auth_status !== "ok") {
    matchWhen.textContent = profile.auth_status === "failed" ? "Needs a new token" : "";
  } else if (profile.match_count == null) {
    matchWhen.textContent = profile.match_count_reason || "Checking";
  } else {
    const stamp = when(profile.match_count_at);
    matchWhen.textContent = profile.match_count_reason || stamp;
  }

  const nameInput = card.querySelector(".profile-name");
  if (document.activeElement !== nameInput && nameInput.value !== (profile.profile_name || "")) {
    nameInput.value = profile.profile_name || "";
  }
  nameInput.disabled = jobBusy(profile);

  const remove = card.querySelector(".remove");
  remove.disabled = jobBusy(profile);

  const authBtn = card.querySelector(".auth-btn");
  if (!authBtn.dataset.bound) {
    authBtn.dataset.bound = "1";
    authBtn.addEventListener("click", () => postAction(profile.id, "auth", authBtn));
  }
  authBtn.disabled = authBusy(profile);
  setStatus(card.querySelector(".auth-part .status"), profile.auth_status);
  setReason(card.querySelector(".auth-part .reason"), profile.auth_reason, profile.auth_status === "failed");
  const expiry = profile.auth_status === "ok" && profile.auth_expires_at
    ? `Session until ${when(profile.auth_expires_at)}`
    : when(profile.auth_at);
  card.querySelector(".auth-when").textContent = expiry;

  const likesInput = card.querySelector(".likes-input");
  if (document.activeElement !== likesInput) {
    likesInput.value = profile.likes_target || 200;
  }
  likesInput.disabled = likesBusy(profile);
  const likesBtn = card.querySelector(".likes-btn");
  if (!likesBtn.dataset.bound) {
    likesBtn.dataset.bound = "1";
    likesBtn.addEventListener("click", () => postAction(profile.id, "likes", likesBtn));
  }
  const likesStop = card.querySelector(".likes-stop");
  if (!likesStop.dataset.bound) {
    likesStop.dataset.bound = "1";
    likesStop.addEventListener("click", () => postAction(profile.id, "likes/stop", likesStop));
  }
  const usable = authReady(profile) && profile.account_status !== "inactive" && profile.account_status !== "blocked" && !profile.token_expired_at;
  const likesLocked = !usable || likesBusy(profile);
  likesBtn.disabled = likesLocked;
  likesStop.disabled = !(likesBusy(profile) || profile.likes_resume);
  likesBtn.title = usable
    ? ""
    : (profile.token_expired_at || profile.account_status === "blocked"
      ? "Blocked. Log in again."
      : (profile.account_status === "inactive"
      ? "Inactive."
      : (profile.auth_reason || "Extract a working auth token before sending likes.")));
  card.querySelector(".likes-part").classList.toggle("is-locked", !usable);
  setStatus(card.querySelector(".likes-part .status"), profile.likes_status);
  setReason(card.querySelector(".likes-part .reason"), profile.likes_reason, profile.likes_status === "failed");
  card.querySelector(".likes-part .hint").hidden = Boolean(profile.likes_reason);
  card.querySelector(".likes-when").textContent = when(profile.likes_at);

  const chatOn = profile.chat_status === "running";
  const start = card.querySelector(".chat-start");
  const stop = card.querySelector(".chat-stop");
  start.disabled = !usable || chatOn;
  start.title = usable
    ? ""
    : (profile.token_expired_at || profile.account_status === "blocked"
      ? "Blocked. Log in again."
      : (profile.account_status === "inactive"
      ? "Inactive."
      : (profile.auth_reason || "Extract a working auth token before starting chat.")));
  stop.disabled = !chatOn;
  card.querySelector(".chat-part").classList.toggle("is-locked", !usable);
  const chatStatus = chatOn ? "running" : (profile.chat_status === "error" ? "error" : "off");
  setStatus(card.querySelector(".chat-part .status"), chatOn ? "running" : chatStatus);
  if (chatOn) card.querySelector(".chat-part .pill").textContent = "Watching";
  setReason(card.querySelector(".chat-part .reason"), profile.chat_reason, profile.chat_status === "error");
  card.querySelector(".chat-part .hint").hidden = Boolean(profile.chat_reason);
  const replies = profile.chat_replies ? `${profile.chat_replies} replies sent` : "";
  const inbound = profile.chat_last_inbound ? `Last incoming: ${profile.chat_last_inbound}` : "";
  card.querySelector(".chat-when").textContent = [replies, inbound].filter(Boolean).join(" · ");
}

function setStatus(slot, status) {
  slot.replaceChildren(pill(status || "idle"));
}

function setReason(el, text, isBad) {
  el.textContent = text || "";
  el.classList.toggle("bad", Boolean(isBad && text));
}

async function postAction(id, action, button) {
  button.disabled = true;
  try {
    const data = await send(`/api/profiles/${id}/${action}`, { method: "POST", body: "{}" });
    banner("");
    render(data);
  } catch (error) {
    banner(error.message);
    refresh().catch(() => {});
  }
}

async function saveName(id, input) {
  try {
    const data = await send(`/api/profiles/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ profile_name: input.value.trim() }),
    });
    banner("");
    render(data);
  } catch (error) {
    banner(error.message);
  }
}

async function saveLikesTarget(id, input) {
  try {
    const data = await send(`/api/profiles/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ likes_target: Number(input.value) }),
    });
    banner("");
    render(data);
  } catch (error) {
    banner(error.message);
  }
}

async function removeAccount(id, button) {
  button.disabled = true;
  try {
    const data = await send(`/api/profiles/${id}`, { method: "DELETE" });
    banner("");
    render(data);
  } catch (error) {
    banner(error.message);
    button.disabled = false;
  }
}

async function addEmails(text) {
  const data = await send("/api/profiles", {
    method: "POST",
    body: JSON.stringify({ text }),
  });
  emailsEl.value = "";
  const added = data.added || 0;
  const updated = data.updated || 0;
  setAddOpen(false);
  banner(`Added ${added}, updated ${updated}.`);
  render(data);
}

async function refresh() {
  const response = await fetch("/api/state", { cache: "no-store" });
  if (!response.ok) throw new Error("The app is not responding.");
  render(await response.json());
}

const addPanel = document.querySelector("#add-panel");
const showAdd = document.querySelector("#show-add");
const addErrorEl = document.querySelector("#add-error");

function addError(text) {
  if (!text) {
    addErrorEl.hidden = true;
    addErrorEl.textContent = "";
    return;
  }
  addErrorEl.hidden = false;
  addErrorEl.textContent = text;
}

function setAddOpen(open) {
  if (open) {
    addError("");
    if (!addPanel.open) addPanel.showModal();
    emailsEl.focus();
  } else if (addPanel.open) {
    addPanel.close();
  }
  showAdd.setAttribute("aria-expanded", addPanel.open ? "true" : "false");
}

showAdd.addEventListener("click", () => setAddOpen(!addPanel.open));

addPanel.addEventListener("close", () => {
  showAdd.setAttribute("aria-expanded", "false");
});

addPanel.addEventListener("click", (event) => {
  const rect = addPanel.getBoundingClientRect();
  const inside = event.clientX >= rect.left && event.clientX <= rect.right
    && event.clientY >= rect.top && event.clientY <= rect.bottom;
  if (!inside) addPanel.close();
});

document.querySelector("#close-add").addEventListener("click", () => setAddOpen(false));

document.querySelector("#add").addEventListener("click", () => {
  addEmails(emailsEl.value).catch((error) => addError(error.message));
});

emailsEl.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
    addEmails(emailsEl.value).catch((error) => addError(error.message));
  }
});

document.querySelector("#import").addEventListener("click", () => {
  document.querySelector("#file").click();
});

document.querySelector("#file").addEventListener("change", async (event) => {
  const file = event.target.files && event.target.files[0];
  event.target.value = "";
  if (!file) return;
  try {
    await addEmails(await file.text());
  } catch (error) {
    addError(error.message);
  }
});

document.querySelector("#auth-all").addEventListener("click", async () => {
  try {
    const data = await send("/api/profiles/auth-all", { method: "POST", body: "{}" });
    banner(`Queued token extraction for ${data.queued || 0} profiles.`);
    render(data);
  } catch (error) {
    banner(error.message);
  }
});

refresh().catch((error) => banner(error.message));
setInterval(() => {
  refresh().catch((error) => banner(error.message));
}, 2000);
