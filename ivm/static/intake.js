const status = document.querySelector("#status");
const folders = document.querySelector("#folders");
const review = document.querySelector("#review");
const reviewBody = document.querySelector("#review-body");
const containerName = document.querySelector("#container-name");

load().catch((error) => {
  status.textContent = error.message;
});

async function load() {
  const body = await api("/api/intake");
  containerName.textContent = body.container;
  // Only folders that are not on the ledger yet need review. Existing vendors are already onboarded.
  const pending = body.folders.filter((item) => !item.on_ledger);
  status.textContent = pending.length
    ? `${pending.length} new vendor folder${pending.length === 1 ? "" : "s"} waiting for import in ${body.container}.`
    : `No new vendor folders. To add a vendor, create a folder such as v-pine with contract.txt in ${body.container}.`;
  folders.replaceChildren();
  pending.forEach((item) => folders.append(row(item)));
}

function row(item) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = "Import and review";
  button.disabled = !item.has_contract;
  button.addEventListener("click", () => openFolder(item, button));
  const files = item.files.length ? item.files.join(", ") : "No files";
  return h("div", { class: "folder-row" }, [
    h("div", {}, [
      h("strong", {}, [item.folder]),
      h("p", { class: "meta" }, [`Not imported yet. ${files}`]),
    ]),
    button,
  ]);
}

async function openFolder(item, button) {
  button.disabled = true;
  status.textContent = `Importing ${item.folder}.`;
  try {
    const result = await api("/api/intake/import?folder=" + encodeURIComponent(item.folder), "POST");
    paintReview(result);
    await load();
    status.textContent = result.imported
      ? `${result.vendor.name} was added to the vendor list and reviewed.`
      : `${result.vendor.name} is already on the vendor list.`;
  } catch (error) {
    status.textContent = error.message;
    button.disabled = false;
  }
}

function paintReview(result) {
  review.hidden = false;
  const findings = result.findings.length
    ? result.findings.map((finding) => h("article", { class: "finding" }, [
        h("p", {}, [
          h("span", { class: "sev " + finding.severity }, [finding.severity]),
          " ",
          h("strong", {}, [finding.title]),
        ]),
        h("p", { class: "meta" }, [finding.agent_label]),
        h("p", {}, [finding.detail]),
        h("p", {}, [finding.recommendation]),
      ]))
    : [h("p", {}, ["Onboarding and contract intelligence reported no findings for this vendor."])];
  const contract = result.contract
    ? `${result.contract.reference} through ${result.contract.end_on}, annual value ${money(result.contract.annual_value)}.`
    : "No contract is stored for this vendor yet.";
  reviewBody.replaceChildren(
    h("p", { class: "summary" }, [
      `${result.vendor.name} is ${result.vendor.status}. ${contract}`,
    ]),
    ...findings,
    h("h3", {}, [result.document.name]),
    h("pre", { class: "doc-text" }, [result.document.text]),
  );
  review.scrollIntoView({ behavior: "smooth", block: "start" });
}

function money(value) {
  return "$" + Number(value).toLocaleString("en-US", { maximumFractionDigits: 0 });
}

async function api(path, method) {
  const response = await fetch(path, { method: method || "GET" });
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
