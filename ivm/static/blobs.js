const status = document.querySelector("#status");
const files = document.querySelector("#files");
const containerName = document.querySelector("#container-name");
const viewer = document.querySelector("#viewer");
const fileName = document.querySelector("#file-name");
const fileText = document.querySelector("#file-text");

load().catch((error) => {
  status.textContent = error.message;
});

async function load() {
  const body = await api("/api/blobs");
  containerName.textContent = body.container;
  status.textContent = body.blobs.length
    ? `${body.blobs.length} files in ${body.container}.`
    : `${body.container} is empty.`;
  files.replaceChildren();
  body.blobs.forEach((blob) => files.append(row(blob)));
  const first = body.blobs[0];
  if (first) openFile(first.name);
}

function row(blob) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "text";
  button.textContent = blob.name;
  button.addEventListener("click", () => openFile(blob.name, button));
  return h("div", { class: "folder-row" }, [
    button,
    h("span", { class: "meta" }, [`${blob.size} bytes`]),
  ]);
}

async function openFile(name, button) {
  if (button) button.disabled = true;
  status.textContent = `Opening ${name}.`;
  try {
    const body = await api("/api/blobs/content?name=" + encodeURIComponent(name));
    viewer.hidden = false;
    fileName.textContent = body.name;
    fileText.textContent = body.text;
    status.textContent = body.name;
  } catch (error) {
    status.textContent = error.message;
  } finally {
    if (button) button.disabled = false;
  }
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
