// Version 1.0.0 checks this entry before allowing updates. The native launcher
// starts directly and has no dependency on Node.js or Electron.
const path = require("node:path");
const { spawn } = require("node:child_process");
const exe = process.platform === "win32" ? "Better Tools Starter.exe" : "better-tools-starter";
const target = process.platform === "darwin"
  ? path.resolve(__dirname, "../../../MacOS/Better Tools Starter")
  : path.resolve(__dirname, "../../..", exe);
spawn(target, process.argv.slice(2), { detached: true, stdio: "ignore" }).unref();
