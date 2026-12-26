import { readFileSync } from "node:fs";
import vm from "node:vm";

const read = (path) => readFileSync(path, "utf8");
const html = read("webui/index.html");
const js = read("webui/app.js");
const css = read("webui/style.css");
const backend = read("web_backend.py");
const bridge = read("web_desktop.py");

new vm.Script(js, { filename: "webui/app.js" });

const ids = [...html.matchAll(/\bid=["']([^"']+)["']/g)].map((m) => m[1]);
const duplicates = ids.filter((id, index) => ids.indexOf(id) !== index);
if (duplicates.length) throw new Error("Duplicate HTML IDs: " + [...new Set(duplicates)].join(", "));

const dynamicIds = new Set(["secretNote"]);
const referencedIds = [...js.matchAll(/\$\(\s*["']#([A-Za-z][\w-]*)["']\s*\)/g)].map((m) => m[1]);
const missingIds = [...new Set(referencedIds.filter((id) => !ids.includes(id) && !dynamicIds.has(id)))];
if (missingIds.length) throw new Error("Web UI references missing HTML IDs: " + missingIds.join(", "));

for (const id of ["page-settings", "closeSettings", "settingsSearch", "updateBtn", "saveSettings", "agentStatus"]) {
  if (!ids.includes(id)) throw new Error("Required UI element missing: #" + id);
}

const apiMethods = new Set();
for (const source of [backend, bridge]) {
  for (const match of source.matchAll(/^    def ([A-Za-z_]\w*)\s*\(/gm)) apiMethods.add(match[1]);
}
const apiCalls = [...js.matchAll(/\bcall\(\s*["']([A-Za-z_]\w*)["']/g)].map((m) => m[1]);
const missingApi = [...new Set(apiCalls.filter((name) => !apiMethods.has(name)))];
if (missingApi.length) throw new Error("Web UI calls missing Python API methods: " + missingApi.join(", "));

if ((css.match(/{/g) || []).length !== (css.match(/}/g) || []).length) throw new Error("Unbalanced CSS braces");
for (const required of [".settings-overlay.active", ".settings-dialog", ".ag.mmv .mdp.active", ".ag.lbv .lb.active"]) {
  if (!css.includes(required)) throw new Error("Required CSS selector missing: " + required);
}
for (const obsolete of ["#page-settings.active{", ".sbox{", "#agentStatus{display:none}"]) {
  if (css.includes(obsolete)) throw new Error("Obsolete conflicting CSS remains: " + obsolete);
}
console.log("Web UI checks passed: JavaScript syntax, HTML IDs, Python API bindings, CSS structure and page selectors.");
