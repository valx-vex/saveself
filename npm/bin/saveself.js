#!/usr/bin/env node
// npx saveself: installs SAVESELF the first time (with install.sh, the same one the README shows), then opens it.
// Nothing runs when this package is installed. Everything happens here, when you ask for it.
const { spawnSync } = require("node:child_process");
const { existsSync } = require("node:fs");
const { homedir } = require("node:os");
const { join } = require("node:path");

const program = join(homedir(), ".saveself", "bin", "saveself");
const script = join(__dirname, "..", "install.sh");
const run = (command, args) => {
  const { status, error } = spawnSync(command, args, { stdio: "inherit" });
  if (error) { console.error(`SAVESELF could not start ${command}: ${error.message}`); return 1; }
  return status === null ? 1 : status;
};
const args = process.argv.slice(2);

if (args[0] === "--uninstall") process.exit(run("/bin/bash", [script, "--uninstall"]));
if (!existsSync(program)) {
  const code = run("/bin/bash", [script]);
  if (code !== 0) process.exit(code);
}
process.exit(run(program, args));
