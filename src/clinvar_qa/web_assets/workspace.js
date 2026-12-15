"use strict";

const byId = (id) => document.getElementById(id);
let session;
let dataset;
let latest;
let before;

function status(id, message, error = false) {
  const element = byId(id);
  element.textContent = message;
  element.classList.toggle("error", error);
}

async function request(path, active, options = {}) {
  const response = await fetch(`/api/v1/${path}`, {
    ...options,
    signal: active.controller.signal,
    headers: {
      Authorization: `Bearer ${active.token}`,
      ...(options.body ? { "Content-Type": "application/json" } : {}),
    },
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "The request failed.");
  return data;
}

function record(list, heading, detail) {
  const item = document.createElement("li");
  const title = document.createElement("strong");
  const text = document.createElement("p");
  title.textContent = heading;
  text.className = "hint";
  text.textContent = detail;
  item.append(title, text);
  list.append(item);
}

const snapshotLabel = (snapshot) =>
  snapshot.release_id || `Sample fixture · ETL run ${snapshot.run_id}`;

async function refreshSnapshots(active) {
  try {
    const snapshots = await request("snapshots", active);
    if (session !== active) return;
    dataset = snapshots.find((entry) => entry.dataset.active)?.dataset;
    const list = byId("snapshots");
    list.replaceChildren();
    status("dataset-status", dataset ? "Queries use the active snapshot." : "No active dataset.");
    for (const entry of snapshots) {
      const { dataset: snapshot, archive_present: archived } = entry;
      const availability = snapshot.active ? "Active" : archived ? "Archive available" : "ETL record";
      record(list, snapshotLabel(snapshot), `${availability} · ${snapshot.row_count.toLocaleString()} variants`);
    }
  } catch (error) {
    if (session === active) status("dataset-status", error.message, true);
  }
}

async function refreshHistory(active, older = false) {
  try {
    const entries = await request(older ? `history?before=${before}` : "history", active);
    if (session !== active) return;
    const list = byId("history");
    if (!older) list.replaceChildren();
    for (const entry of entries) {
      const state = entry.status === "ok" ? `${entry.result_row_count} rows` : entry.status;
      record(list, `${entry.asked_by} · ${state}`,
        `${new Date(entry.logged_at).toLocaleString()} · ${entry.model_name} · ${entry.release_id || (entry.etl_run_id ? `ETL run ${entry.etl_run_id}` : "Dataset unavailable")}`);
    }
    before = entries.at(-1)?.query_id;
    byId("older").hidden = entries.length < 25;
    status("history-status", list.children.length ? "" : "No query entries yet.");
  } catch (error) {
    if (session === active) status("history-status", error.message, true);
  }
}

byId("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button");
  const active = { token: byId("token").value.trim(), controller: new AbortController() };
  byId("token").value = "";
  button.disabled = true;
  status("login-status", "Checking team access…");
  try {
    const user = await request("me", active);
    session = active;
    byId("session-name").textContent = `${user.username} · ${user.role}`;
    byId("sign-out").hidden = false;
    byId("login").hidden = true;
    byId("workspace").hidden = false;
    byId("question").focus();
    await Promise.all([refreshSnapshots(active), refreshHistory(active)]);
  } catch (error) {
    status("login-status", error.message, true);
  } finally {
    button.disabled = false;
  }
});

byId("sign-out").addEventListener("click", () => {
  session.controller.abort();
  session = dataset = latest = before = undefined;
  byId("workspace").hidden = true;
  byId("result").hidden = true;
  byId("sign-out").hidden = true;
  byId("session-name").textContent = "";
  byId("question").value = "";
  byId("rows").replaceChildren();
  byId("history").replaceChildren();
  byId("snapshots").replaceChildren();
  for (const id of ["answer", "answer-source", "answer-dataset", "answer-checksum",
    "query-sql", "query-parameters"]) byId(id).textContent = "";
  status("query-status", "");
  status("history-status", "");
  status("dataset-status", "");
  status("login-status", "");
  byId("query-form").querySelector("button[type=submit]").disabled = false;
  byId("login").hidden = false;
  byId("token").focus();
});

function renderAnswer(result) {
  latest = result;
  byId("answer").textContent = result.answer;
  byId("answer-source").textContent = result.source === "template" ? "Reviewed SQL template" : result.model;
  byId("answer-dataset").textContent = result.dataset ? snapshotLabel(result.dataset) : "Unavailable";
  byId("answer-checksum").textContent = result.dataset?.file_sha256 || "Unavailable";
  byId("query-sql").textContent = result.sql;
  byId("query-parameters").textContent = result.parameters.length
    ? `Parameters: ${result.parameters.join(", ")}` : "";
  const table = document.createElement("table");
  const header = table.createTHead().insertRow();
  for (const column of result.columns) {
    const cell = document.createElement("th");
    cell.scope = "col";
    cell.textContent = column;
    header.append(cell);
  }
  const body = table.createTBody();
  for (const row of result.rows) {
    const line = body.insertRow();
    for (const value of row) {
      line.insertCell().textContent = value === null ? "NULL" :
        typeof value === "object" ? JSON.stringify(value) : String(value);
    }
  }
  byId("rows").replaceChildren(...(result.rows.length ? [table] : []));
  byId("result").hidden = false;
}

byId("query-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const active = session;
  if (!active) return;
  const button = event.currentTarget.querySelector("button[type=submit]");
  button.disabled = true;
  byId("result").hidden = true;
  latest = undefined;
  status("query-status", "Running the query. Model-generated SQL may take a few minutes.");
  try {
    const result = await request("questions", active, {
      method: "POST",
      body: JSON.stringify({
        question: byId("question").value,
        snapshot_sha256: dataset?.file_sha256 ?? null,
      }),
    });
    if (session !== active) return;
    renderAnswer(result);
    status("query-status", "");
  } catch (error) {
    if (session === active) status("query-status", error.message, true);
  } finally {
    if (session === active) {
      button.disabled = false;
      await Promise.all([refreshHistory(active), refreshSnapshots(active)]);
    }
  }
});

byId("example").addEventListener("click", () => {
  byId("question").value = "Gene summary for WDR35";
  byId("question").focus();
});
byId("refresh").addEventListener("click", () => {
  if (session) refreshSnapshots(session);
});
byId("older").addEventListener("click", async () => {
  const button = byId("older");
  button.disabled = true;
  try {
    if (session && before) await refreshHistory(session, true);
  } finally {
    button.disabled = false;
  }
});
byId("download").addEventListener("click", () => {
  if (!latest) return;
  const blob = new Blob([JSON.stringify(latest, null, 2)], { type: "application/json" });
  const href = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = href;
  link.download = "clinvar-answer.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(href), 1000);
});
