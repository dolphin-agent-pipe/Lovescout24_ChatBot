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
  return date.toLocaleString();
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

function render(state) {
  activityEl.textContent = state.activity || "Idle";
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
  const email = document.createElement("h2");
  email.className = "email";
  const meta = document.createElement("p");
  meta.className = "meta";
  titleWrap.append(email, meta);
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "danger remove";
  remove.textContent = "Remove";
  remove.addEventListener("click", () => removeAccount(profile.id, remove));
  const match = document.createElement("div");
  match.className = "match-count";
  const number = document.createElement("span");
  number.className = "match-number";
  number.textContent = "—";
  const label = document.createElement("span");
  label.className = "match-label";
  label.textContent = "Matches";
  const updated = document.createElement("p");
  updated.className = "when match-when";
  match.append(number, label, updated);
  head.append(titleWrap, match, remove);

  const nameLabel = document.createElement("label");
  nameLabel.className = "field";
  nameLabel.append("MoreLogin profile name");
  const nameInput = document.createElement("input");
  nameInput.type = "text";
  nameInput.className = "profile-name";
  nameInput.placeholder = "MoreLogin profile name, if the line above is only a label";
  nameInput.addEventListener("change", () => saveName(profile.id, nameInput));
  nameLabel.append(nameInput);

  const parts = document.createElement("div");
  parts.className = "parts";
  parts.append(authPart(), likesPart(profile.id), chatPart(profile.id));
  card.append(head, nameLabel, parts);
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
  section.append(top, actions, reasonEl(), timeEl("auth-when"));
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
  actions.append(input, button);
  const hint = document.createElement("p");
  hint.className = "hint";
  hint.textContent = "Default 200. Stays off until a token is saved.";
  section.append(top, actions, reasonEl(), timeEl("likes-when"), hint);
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
  hint.textContent = "Waits for a new incoming message, then replies. Messages already in the inbox are left alone. Reply text is not configured yet.";
  section.append(top, actions, reasonEl(), timeEl("chat-when"), hint);
  section.querySelector(".chat-start").addEventListener("click", () => postAction(id, "chat/start", start));
  section.querySelector(".chat-stop").addEventListener("click", () => postAction(id, "chat/stop", stop));
  return section;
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
  const matchNumber = card.querySelector(".match-number");
  const matchWhen = card.querySelector(".match-when");
  const matchBox = card.querySelector(".match-count");
  const inactive = profile.account_status === "inactive";
  const expiredAt = profile.token_expired_at || "";
  matchBox.classList.toggle("is-inactive", inactive || Boolean(expiredAt));
  if (expiredAt && (profile.auth_status === "queued" || profile.auth_status === "running")) {
    matchNumber.textContent = "Expired";
    matchWhen.textContent = "Updating token…";
  } else if (expiredAt) {
    matchNumber.textContent = "Expired";
    matchWhen.textContent = `Token expired ${when(expiredAt)}`;
  } else if (inactive) {
    matchNumber.textContent = "Inactive";
    const since = when(profile.inactive_at);
    matchWhen.textContent = since
      ? `Since ${since}`
      : (profile.match_count_reason || "LoveScout did not accept this profile.");
  } else if (profile.auth_status !== "ok") {
    matchNumber.textContent = profile.match_count == null ? "—" : String(profile.match_count);
    matchWhen.textContent = profile.auth_status === "failed"
      ? "Needs a new token"
      : "Needs a token";
  } else if (profile.match_count == null) {
    matchNumber.textContent = "…";
    matchWhen.textContent = profile.match_count_reason || "Checking…";
  } else {
    matchNumber.textContent = String(profile.match_count);
    const stamp = when(profile.match_count_at);
    matchWhen.textContent = profile.match_count_reason || (stamp ? `Updated ${stamp}` : "Updates every 2 minutes");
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
  const usable = authReady(profile) && profile.account_status !== "inactive" && !profile.token_expired_at;
  const likesLocked = !usable || likesBusy(profile);
  likesBtn.disabled = likesLocked;
  likesBtn.title = usable
    ? ""
    : (profile.token_expired_at
      ? "Token expired."
      : (profile.account_status === "inactive"
      ? "Inactive."
      : (profile.auth_reason || "Extract a working auth token before sending likes.")));
  card.querySelector(".likes-part").classList.toggle("is-locked", !usable);
  setStatus(card.querySelector(".likes-part .status"), profile.likes_status);
  setReason(card.querySelector(".likes-part .reason"), profile.likes_reason, profile.likes_status === "failed");
  card.querySelector(".likes-when").textContent = when(profile.likes_at);

  const chatOn = profile.chat_status === "running";
  const start = card.querySelector(".chat-start");
  const stop = card.querySelector(".chat-stop");
  start.disabled = !usable || chatOn;
  start.title = usable
    ? ""
    : (profile.token_expired_at
      ? "Token expired."
      : (profile.account_status === "inactive"
      ? "Inactive."
      : (profile.auth_reason || "Extract a working auth token before starting chat.")));
  stop.disabled = !chatOn;
  card.querySelector(".chat-part").classList.toggle("is-locked", !usable);
  const chatStatus = chatOn ? "running" : (profile.chat_status === "error" ? "error" : "off");
  setStatus(card.querySelector(".chat-part .status"), chatOn ? "running" : chatStatus);
  if (chatOn) card.querySelector(".chat-part .pill").textContent = "Watching";
  setReason(card.querySelector(".chat-part .reason"), profile.chat_reason, profile.chat_status === "error");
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
  banner(`Added ${added}, updated ${updated}.`);
  render(data);
}

async function refresh() {
  const response = await fetch("/api/state", { cache: "no-store" });
  if (!response.ok) throw new Error("The app is not responding.");
  render(await response.json());
}

document.querySelector("#add").addEventListener("click", () => {
  addEmails(emailsEl.value).catch((error) => banner(error.message));
});

emailsEl.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
    addEmails(emailsEl.value).catch((error) => banner(error.message));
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
    banner(error.message);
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
