const board = document.querySelector("#board");
const note = document.querySelector("#note");
const chip = document.querySelector("#model-chip");
const runButton = document.querySelector("#run");
const resetButton = document.querySelector("#reset");

let snapshot = null;
let viewedId = null;
let vendorFilter = null;
let findingId = null;
const cycleCache = new Map();

runButton.addEventListener("click", () => {
  runCycle().catch((error) => setNote(error.message));
});

resetButton.addEventListener("click", () => {
  if (!window.confirm("Reset the demo ledger and delete monitoring cycles?")) return;
  resetDemo().catch((error) => setNote(error.message));
});

load().catch((error) => setNote(error.message));

async function load() {
  setNote("Loading the vendor ledger.");
  snapshot = await api("/api/state");
  viewedId = snapshot.cycle ? snapshot.cycle.id : null;
  setNote(snapshot.cycle ? "" : "Roster scores come from the ledger. Run a cycle to review them.");
  render();
}

async function runCycle() {
  runButton.disabled = true;
  setNote("The supervisor is reviewing the ledger.");
  try {
    snapshot = await api("/api/cycles", { method: "POST" });
    viewedId = snapshot.cycle ? snapshot.cycle.id : null;
    vendorFilter = null;
    findingId = null;
    cycleCache.clear();
    const count = snapshot.cycle ? snapshot.cycle.findings.length : 0;
    setNote(`Cycle ${snapshot.cycle.id} prepared ${count} findings. Drafts are held for release.`);
  } finally {
    render();
  }
}

async function resetDemo() {
  resetButton.disabled = true;
  try {
    snapshot = await api("/api/demo/reset", { method: "POST" });
    viewedId = null;
    vendorFilter = null;
    findingId = null;
    cycleCache.clear();
    setNote("Demo ledger reset. Previous cycles were deleted.");
  } finally {
    resetButton.disabled = false;
    render();
  }
}

async function approve(actionId) {
  await api(`/api/actions/${encodeURIComponent(actionId)}/approve`, { method: "POST" });
  cycleCache.clear();
  snapshot = await api("/api/state");
  if (viewedId && (!snapshot.cycle || viewedId !== snapshot.cycle.id)) {
    const body = await api(`/api/cycles/${encodeURIComponent(viewedId)}`);
    cycleCache.set(viewedId, body.cycle);
  }
  setNote("Approval recorded on the ledger. Nothing was sent.");
  render();
}

async function openCycle(id) {
  if (snapshot.cycle && snapshot.cycle.id === id) {
    viewedId = id;
    render();
    return;
  }
  if (!cycleCache.has(id)) {
    const body = await api(`/api/cycles/${encodeURIComponent(id)}`);
    cycleCache.set(id, body.cycle);
  }
  viewedId = id;
  render();
}

function render() {
  paintChip();
  board.replaceChildren();
  if (!snapshot) return;
  const viewed = currentCycle();
  board.append(kpis(viewed), layout(viewed), cyclePanel(viewed), drafts(viewed), footer());
}

function paintChip() {
  if (!snapshot) return;
  const model = snapshot.model;
  runButton.disabled = !model.configured;
  chip.className = "chip";
  chip.title = model.detail || "";
  if (!model.configured) {
    chip.classList.add("bad");
    chip.textContent = "Model not configured";
  } else if (model.uses_pretrained_model) {
    chip.classList.add("warn");
    const name = model.provider === "foundry" ? "Foundry connected"
      : model.provider === "openai" ? "OpenAI connected"
      : "Pretrained model connected";
    chip.textContent = name;
  } else {
    chip.classList.add("ok");
    chip.textContent = "No pretrained model";
  }
}

function currentCycle() {
  if (!snapshot || !snapshot.cycle) return null;
  if (!viewedId || viewedId === snapshot.cycle.id) return snapshot.cycle;
  return cycleCache.get(viewedId) || snapshot.cycle;
}

function kpis(viewed) {
  const findings = viewed ? viewed.findings : [];
  const actions = viewed ? viewed.actions : [];
  const severe = findings.filter((item) => item.severity === "critical" || item.severity === "high").length;
  const waiting = actions.filter((item) => item.status === "draft").length;
  const top = snapshot.vendors[0];
  return h("section", { class: "kpis" }, [
    kpi("Vendors", String(snapshot.vendors.length), `Review date ${snapshot.as_of}`),
    kpi("Findings", String(findings.length), viewed ? viewed.id : "No cycle yet"),
    kpi("High or critical", String(severe), "From the cycle on screen"),
    kpi("Drafts waiting", String(waiting), top ? `Highest score ${formatScore(top.risk_score)} · ${top.name}` : ""),
  ]);
}

function kpi(label, value, extra) {
  return h("article", { class: "kpi" }, [
    h("span", {}, [label]),
    h("strong", {}, [value]),
    h("em", {}, [extra]),
  ]);
}

function layout(viewed) {
  return h("section", { class: "layout" }, [roster(), findingList(viewed)]);
}

function roster() {
  const table = h("table", {}, [
    h("thead", {}, [
      h("tr", {}, [
        h("th", { scope: "col" }, ["Vendor"]),
        h("th", { scope: "col" }, ["Status"]),
        h("th", { scope: "col" }, ["Risk"]),
        h("th", { scope: "col" }, ["On time"]),
        h("th", { scope: "col" }, ["Defect"]),
        h("th", { scope: "col" }, ["Contract"]),
      ]),
    ]),
    h("tbody", {}, snapshot.vendors.map((vendor) => vendorRow(vendor))),
  ]);
  return h("section", { class: "panel" }, [
    h("h2", {}, ["Ledger"]),
    h("div", { class: "table-wrap" }, [table]),
  ]);
}

function vendorRow(vendor) {
  const selected = vendorFilter === vendor.id;
  const nameBits = [
    h("strong", {}, [vendor.name]),
    h("span", { class: "sub" }, [`${vendor.category} · ${vendor.country}`]),
  ];
  if (vendor.gaps.length) nameBits.push(h("span", { class: "sub" }, [vendor.gaps.join("; ")]));
  const button = h("button", { type: "button", class: "linkish" }, nameBits);
  button.setAttribute("aria-pressed", selected ? "true" : "false");
  button.addEventListener("click", () => {
    vendorFilter = selected ? null : vendor.id;
    render();
  });
  const risk = h("div", {}, [
    h("span", { class: `num band ${vendor.band}` }, [`${formatScore(vendor.risk_score)} ${vendor.band}`]),
  ]);
  if (vendor.drivers.length) {
    const notes = [h("summary", {}, ["Why this score"])];
    vendor.drivers.forEach((driver) => notes.push(h("span", { class: "sub" }, [driver])));
    risk.append(h("details", {}, notes));
  }
  return h("tr", { class: selected ? "is-selected" : "" }, [
    h("th", { scope: "row" }, [button]),
    h("td", {}, [h("span", { class: `tag ${vendor.status}` }, [label(vendor.status)])]),
    h("td", {}, [risk]),
    h("td", { class: "num" }, [vendor.on_time_percent === null ? "—" : `${vendor.on_time_percent.toFixed(1)}%`]),
    h("td", { class: "num" }, [vendor.defect_percent === null ? "—" : `${vendor.defect_percent.toFixed(1)}%`]),
    h("td", {}, [formatContract(vendor)]),
  ]);
}

function findingList(viewed) {
  const section = h("section", { class: "panel" }, [h("h2", {}, ["Findings"])]);
  if (!viewed) {
    section.append(h("p", { class: "empty" }, [
      "Run a monitoring cycle to have the supervisor review onboarding, risk, delivery, contracts, and alternates.",
    ]));
    return section;
  }
  let findings = viewed.findings;
  if (vendorFilter) {
    const vendor = snapshot.vendors.find((item) => item.id === vendorFilter);
    section.append(h("p", { class: "meta" }, [
      `Filtered to ${vendor ? vendor.name : vendorFilter}. `,
    ]));
    const clear = h("button", { type: "button", class: "text" }, ["Show all"]);
    clear.addEventListener("click", () => {
      vendorFilter = null;
      render();
    });
    section.append(clear);
    findings = findings.filter((item) => item.vendor_id === vendorFilter);
  }
  if (!findings.length) {
    section.append(h("p", { class: "empty" }, ["No findings for this selection."]));
    return section;
  }
  if (!findings.some((item) => item.id === findingId)) findingId = findings[0].id;
  const picker = h("select", { id: "finding-picker", class: "finding-picker" });
  findings.forEach((finding) => {
    picker.append(h("option", { value: finding.id }, [
      `${label(finding.severity)} · ${finding.vendor_name} · ${finding.title}`,
    ]));
  });
  picker.value = findingId;
  const detail = h("div", {});
  const show = () => {
    findingId = picker.value;
    const finding = findings.find((item) => item.id === findingId) || findings[0];
    detail.replaceChildren(h("article", { class: "finding" }, [
      h("div", {}, [
        h("span", { class: `sev ${finding.severity}` }, [label(finding.severity)]),
        " ",
        h("span", { class: "who" }, [finding.agent_label]),
      ]),
      h("h3", {}, [finding.title]),
      h("p", { class: "who" }, [finding.vendor_name]),
      h("p", {}, [finding.detail]),
      h("p", {}, [finding.recommendation]),
    ]));
  };
  picker.addEventListener("change", show);
  section.append(h("label", { class: "sub", for: "finding-picker" }, [
    `${findings.length} findings. Choose one.`,
  ]));
  section.append(picker);
  section.append(detail);
  show();
  return section;
}

function cyclePanel(viewed) {
  const section = h("section", { class: "panel" }, [h("h2", {}, ["Supervisor"])]);
  if (!viewed) {
    section.append(h("p", { class: "empty" }, ["No cycle has been stored yet."]));
    section.append(h("p", { class: "meta" }, [snapshot.model.detail]));
    return section;
  }
  if (snapshot.cycle && viewed.id !== snapshot.cycle.id) {
    section.append(h("p", { class: "meta" }, ["Showing an earlier cycle. Roster scores are the current ledger."]));
  }
  section.append(h("p", { class: "summary" }, [viewed.summary]));
  const modelLine = viewed.used_pretrained_model
    ? "This cycle used a pretrained model."
    : "This cycle did not call a pretrained model.";
  section.append(h("p", { class: "meta" }, [
    `${viewed.id} · ${viewed.started_at} · ${modelLine}`,
    viewed.model_note ? ` ${viewed.model_note}` : "",
  ]));
  section.append(h("div", { class: "agents" }, viewed.agents.map((agent) => h("span", {}, [agent.label]))));
  section.append(promptDisclosure("Prompt reserved for a future model", viewed.summary_prompt));
  if (snapshot.history.length) {
    const row = h("div", { class: "history-row" }, []);
    snapshot.history.forEach((item) => {
      const button = h("button", {
        type: "button",
        class: item.id === viewed.id ? "history is-current" : "history",
      }, [`${item.id} · ${item.finding_count} findings`]);
      button.addEventListener("click", () => {
        openCycle(item.id).catch((error) => setNote(error.message));
      });
      row.append(button);
    });
    section.append(h("div", { class: "stack" }, [h("h2", {}, ["Cycles"]), row]));
  }
  section.append(h("p", { class: "meta" }, [snapshot.model.detail]));
  return section;
}

function drafts(viewed) {
  const section = h("section", { class: "panel" }, [h("h2", {}, ["Prepared communications"])]);
  if (!viewed) {
    section.append(h("p", { class: "empty" }, ["Emails are prepared here and are not sent."]));
    return section;
  }
  let actions = viewed.actions;
  if (vendorFilter) actions = actions.filter((item) => item.vendor_id === vendorFilter);
  if (!actions.length) {
    section.append(h("p", { class: "empty" }, ["No draft for this selection."]));
    return section;
  }
  actions.forEach((action) => section.append(draftCard(action)));
  return section;
}

function draftCard(action) {
  const email = action.email;
  const released = action.status === "approved";
  const button = h("button", { type: "button" }, [released ? "Approved" : "Approve for release"]);
  button.disabled = released;
  if (!released) {
    button.addEventListener("click", () => {
      button.disabled = true;
      approve(action.id).catch((error) => {
        button.disabled = false;
        setNote(error.message);
      });
    });
  }
  const card = h("article", { class: "draft" }, [
    h("div", {}, [
      h("span", { class: `sev ${action.kind === "escalation" ? "high" : action.kind === "follow_up" ? "medium" : "low"}` }, [action.kind_label]),
      " ",
      h("span", { class: "who" }, [action.vendor_name]),
    ]),
    h("h3", {}, [email.subject]),
    h("p", { class: "who" }, [`To ${email.to.join(", ")}${email.cc.length ? ` · Cc ${email.cc.join(", ")}` : ""}`]),
    h("div", { class: "mail" }, [email.body]),
    button,
    released ? h("p", { class: "meta" }, [`Approved ${action.approved_at}. Nothing was sent.`]) : "",
    promptDisclosure("Prompt reserved for a future model", action.model_prompt),
  ]);
  return card;
}

function promptDisclosure(title, text) {
  return h("details", {}, [
    h("summary", {}, [title]),
    h("pre", {}, [text || ""]),
  ]);
}

function footer() {
  return h("p", { class: "footer" }, [
    "Drafts stay in this ledger until you connect a mailbox. Switching MODEL_PROVIDER to http later reuses the stored prompts without changing the agents.",
  ]);
}

function formatScore(score) {
  const rounded = Math.round(score * 10) / 10;
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
}

function formatContract(vendor) {
  if (vendor.days_to_contract_end === null || vendor.days_to_contract_end === undefined) return "No contract";
  const days = vendor.days_to_contract_end;
  const when = days < 0 ? `${-days}d past end` : `${days}d left`;
  return vendor.contract_reference ? `${vendor.contract_reference} · ${when}` : when;
}

function label(value) {
  return value.replaceAll("_", " ").replace(/^\w/, (char) => char.toUpperCase());
}

function setNote(text) {
  note.textContent = text;
}

async function api(path, options) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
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
