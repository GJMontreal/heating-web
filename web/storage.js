import { get } from "./api.js";
import { el } from "./dom.js";
import { share, storageText } from "./format.js";

const REFRESH_MS = 60000;
const container = document.getElementById("storage");

function bar(storage) {
  const fill = document.createElement("i");
  fill.style.width = `${share(storage.history_bytes, storage.total_bytes) * 100}%`;
  return el("div", { className: "storage-bar" }, [fill]);
}

async function load() {
  try {
    const storage = await get("/api/storage");
    const text = el("span", { text: storageText(storage) });
    container.replaceChildren(...(storage.mounted ? [bar(storage), text] : [text]));
  } catch (error) {
    container.replaceChildren();
  }
}

export function startStorage() {
  load();
  setInterval(load, REFRESH_MS);
}
