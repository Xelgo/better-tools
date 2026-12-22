// Run with node bundle-dcs.cjs <path to the CDT 41 git checkout>.
// Read committed blobs only. No extension installation or upstream build is required.
const { execFileSync } = require("node:child_process");
const { mkdirSync, writeFileSync } = require("node:fs");
const { join } = require("node:path");
const { transformSync } = require("esbuild");

const revision = "c92d2273659edcbb82081199a8330bed5b113faf";
const out = join(__dirname, "web", "dcs");
const read = (name) => execFileSync("git", ["show", revision + ":" + name], {
  cwd: process.argv[2], encoding: "utf8",
});
const core = (name) => read("resources/preview-core/" + name);
mkdirSync(out, { recursive: true });
writeFileSync(join(out, "LICENSE-CDT.txt"), read("LICENSE"));
writeFileSync(join(out, "LICENSE-preview-core.txt"), core("LICENSE"));
function bundle(loader, names) {
  const source = names.map(core).join(loader === "js" ? "\n;\n" : "\n");
  const { code } = transformSync(source, { loader, minify: true, charset: "utf8", legalComments: "inline" });
  const notice = "/*! CDT 41 + 1c-form-viewer, MIT. See LICENSE-CDT.txt and LICENSE-preview-core.txt. */\n";
  writeFileSync(join(out, "core.min." + loader), notice + code);
}
bundle("js", ["host/pictures.js", "xml-util.js", "host/query-core.js", "dcs-preview.js"]);
bundle("css", ["dcs.css", "dcs-edit.css", "host/host.css"]);
