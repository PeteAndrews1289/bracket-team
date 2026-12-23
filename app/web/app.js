"use strict";

const UNREACHABLE = "Couldn't reach the server. Try again.";
const LOAD_FAILED = "Couldn't reach the server. Reload the page to try again.";

const byId = (id) => document.getElementById(id);
const joinForm = byId("join");
const nameInput = byId("name");
const joinButton = byId("join-button");
const memberSection = byId("member");
const picksForm = byId("picks");
const saveButton = byId("save");

let games = [];              // in bracket order
const selects = new Map();   // game id -> its drop-down
let picks = new Map();       // game id -> team name
let leaderboardRequest = 0;

function showStatus(text) {
  byId("status").textContent = text;
}

function showAlert(text) {
  byId("alert").textContent = text;
}

function clearMessages() {
  showStatus("");
  showAlert("");
}

/* Returns {ok, status, body}. Throws if the request fails or the answer isn't JSON. */
async function api(method, path, data) {
  const options = { method, credentials: "same-origin", cache: "no-store" };
  if (data !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(data);
  }
  const response = await fetch(path, options);
  const body = await response.json();
  return { ok: response.ok, status: response.status, body };
}

async function read(path) {
  const answer = await api("GET", path);
  if (!answer.ok) throw new Error("Request failed");
  return answer.body;
}

function errorText(answer) {
  const message = answer.body && answer.body.message;
  return typeof message === "string" ? message : UNREACHABLE;
}

/* ---------- Bracket ---------- */

function buildBracket() {
  const rounds = new Map();
  games.forEach((game, index) => {
    if (!rounds.has(game.round)) rounds.set(game.round, []);
    rounds.get(game.round).push({ game, index });
  });

  const columns = [...rounds.keys()].sort((a, b) => a - b).map((round) => {
    const column = document.createElement("div");
    column.className = "round";
    const heading = document.createElement("h2");
    heading.textContent = "Round " + round;
    column.append(heading);

    for (const { game, index } of rounds.get(round)) {
      const box = document.createElement("div");
      box.className = "game";
      const label = document.createElement("label");
      label.htmlFor = "game-" + index;
      label.textContent = game.id;
      const select = document.createElement("select");
      select.id = "game-" + index;
      select.addEventListener("change", () => {
        if (select.value) picks.set(game.id, select.value);
        else picks.delete(game.id);
        clearMessages();
        updateOptions();
      });
      selects.set(game.id, select);
      box.append(label, select);
      column.append(box);
    }
    return column;
  });

  byId("rounds").replaceChildren(...columns);
}

/* Fills every drop-down and clears picks that are no longer possible.
   Earlier games are settled first, whatever order the games are listed in. */
function updateOptions() {
  const byGameId = new Map(games.map((game) => [game.id, game]));
  const settled = new Set();

  function settle(game) {
    if (settled.has(game.id)) return;
    settled.add(game.id);

    const teams = new Set();
    for (const slot of game.slots) {
      if ("team" in slot) {
        teams.add(slot.team);
      } else {
        settle(byGameId.get(slot.winner_of));
        if (picks.has(slot.winner_of)) teams.add(picks.get(slot.winner_of));
      }
    }
    if (picks.has(game.id) && !teams.has(picks.get(game.id))) picks.delete(game.id);

    const select = selects.get(game.id);
    select.replaceChildren(new Option("", ""), ...[...teams].map((team) => new Option(team, team)));
    select.value = picks.has(game.id) ? picks.get(game.id) : "";
  }

  games.forEach(settle);
}

/* ---------- Who is playing ---------- */

function showVisitor() {
  memberSection.hidden = true;
  joinForm.hidden = false;
}

function showMember(name, savedPicks) {
  picks = new Map(Object.entries(savedPicks));
  byId("playing").textContent = "Playing as " + name;
  updateOptions();
  joinForm.hidden = true;
  memberSection.hidden = false;
}

async function showMe() {
  const me = await read("/api/me");
  if (me.name === null) showVisitor();
  else showMember(me.name, me.picks);
}

joinForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearMessages();
  joinButton.disabled = true;
  try {
    const answer = await api("POST", "/api/join", { name: nameInput.value });
    if (answer.ok) {
      showMember(answer.body.name, {});
    } else {
      showAlert(errorText(answer));
      // Joined already, for example in another tab: show who this browser is.
      // "That name is taken." is also a 409, and /api/me then says visitor.
      if (answer.status === 409) await showMe();
    }
  } catch {
    showAlert(UNREACHABLE);
  } finally {
    joinButton.disabled = false;
  }
});

picksForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearMessages();
  saveButton.disabled = true;
  const chosen = games
    .filter((game) => picks.has(game.id))
    .map((game) => [game.id, picks.get(game.id)]);
  try {
    const answer = await api("PUT", "/api/picks", { picks: Object.fromEntries(chosen) });
    if (answer.ok) {
      const missing = answer.body.missing;
      showStatus(missing.length ? "Missing: " + missing.join(", ") : "Bracket complete");
      await loadLeaderboard();
    } else {
      showAlert(errorText(answer));
      // The server no longer knows this session, so offer to join again.
      if (answer.status === 401) showVisitor();
    }
  } catch {
    showAlert(UNREACHABLE);
  } finally {
    saveButton.disabled = false;
  }
});

/* ---------- Leaderboard ---------- */

async function loadLeaderboard() {
  const request = ++leaderboardRequest;
  try {
    const { rows } = await read("/api/leaderboard");
    if (request !== leaderboardRequest) return; // a newer read is on its way
    byId("rows").replaceChildren(...rows.map((row) => {
      const line = document.createElement("tr");
      for (const value of [row.rank, row.name, row.points]) {
        const cell = document.createElement("td");
        cell.textContent = value;
        line.append(cell);
      }
      return line;
    }));
  } catch {
    if (request === leaderboardRequest) showAlert(UNREACHABLE);
  }
}

byId("refresh").addEventListener("click", () => {
  clearMessages();
  loadLeaderboard();
});

/* ---------- Page load ---------- */

async function start() {
  loadLeaderboard();
  try {
    games = (await read("/api/bracket")).games;
    buildBracket();
    await showMe();
  } catch {
    showAlert(LOAD_FAILED);
  }
}

start();
