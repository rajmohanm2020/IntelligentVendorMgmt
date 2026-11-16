const board = document.querySelector("#board");
const status = document.querySelector("#status");
const input = document.querySelector("#q");
const question = new URLSearchParams(window.location.search).get("q") || "";
input.value = question;

if (!question.trim()) {
  status.textContent = "Enter a question to call an agent.";
} else {
  load(question.trim()).catch((error) => {
    status.textContent = error.message;
  });
}

async function load(text) {
  status.textContent = "Calling the agent.";
  const result = await api("/api/ask?q=" + encodeURIComponent(text));
  status.textContent = "";
  board.replaceChildren(render(result));
}

function render(result) {
  const panel = h("section", { class: "panel" }, [
    h("h2", {}, ["Answer"]),
    h("div", { class: "agents" }, result.agents.map((agent) => h("span", {}, [agent.label]))),
    h("p", { class: "summary" }, [result.answer]),
  ]);
  if (result.model_note) {
    panel.append(h("p", { class: "meta" }, [result.model_note]));
  }
  if (result.rows.length && result.columns.length) {
    panel.append(table(result.columns, result.rows));
  }
  const providerLabel = result.model_provider && result.model_provider !== "template"
    ? ` (${result.model_provider})`
    : "";
  const modelLine = result.used_pretrained_model
    ? `A pretrained model${providerLabel} chose the agent.`
    : "Rules chose the agent. No pretrained model was called.";
  panel.append(h("p", { class: "meta" }, [modelLine]));
  panel.append(h("details", {}, [
    h("summary", {}, [result.used_pretrained_model ? "Routing prompt and system instruction" : "Prompt reserved for a future model"]),
    h("pre", {}, [result.model_prompt || ""]),
  ]));
  return panel;
}

function table(columns, rows) {
  const head = h("tr", {}, columns.map((column) => h("th", { scope: "col" }, [column])));
  const body = h("tbody", {}, rows.map((row) => h("tr", {}, row.map((cell, index) => {
    const tag = index === 0 ? "th" : "td";
    const attrs = index === 0 ? { scope: "row" } : {};
    return h(tag, attrs, [cell]);
  }))));
  return h("div", { class: "table-wrap" }, [h("table", {}, [h("thead", {}, [head]), body])]);
}

async function api(path) {
  const response = await fetch(path);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = body.detail;
    throw new Error(typeof detail === "string" ? detail : "Request failed");
  }
  return body;
}

function h(tag, attrs, children) {
  const node = document.createElement(tag);
  Object.entries(attrs || {}).forEach(([key, value]) => {
    if (key === "class") node.className = value;
    else if (value !== null && value !== undefined) node.setAttribute(key, value);
  });
  (children || []).forEach((child) => {
    if (child === null || child === undefined || child === "") return;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  });
  return node;
}
