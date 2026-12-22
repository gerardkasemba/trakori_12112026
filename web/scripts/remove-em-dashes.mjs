// Remove the em dash from the website source.
// Run from web/: node scripts/remove-em-dashes.mjs
// Add --dry-run to list the files without changing them.

import { readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const dryRun = process.argv.includes("--dry-run");
const extensions = new Set([".ts", ".tsx", ".css", ".html", ".md"]);

function filesIn(folder) {
  const found = [];
  for (const name of readdirSync(folder)) {
    const path = join(folder, name);
    if (statSync(path).isDirectory()) found.push(...filesIn(path));
    else if (extensions.has(name.slice(name.lastIndexOf(".")))) found.push(path);
  }
  return found;
}

function withoutEmDash(text) {
  return text
    .replaceAll(" — ", ", ")
    .replaceAll("—", "None");
}

let changed = 0;
let removed = 0;
for (const path of filesIn(root)) {
  const before = readFileSync(path, "utf8");
  if (!before.includes("—")) continue;
  const count = before.split("—").length - 1;
  const after = withoutEmDash(before);
  changed += 1;
  removed += count;
  console.log(`${relative(root, path)}: ${count}`);
  if (!dryRun) writeFileSync(path, after);
}

if (changed === 0) console.log("No em dashes left on the website.");
else console.log(`${dryRun ? "Would remove" : "Removed"} ${removed} em dash${removed === 1 ? "" : "es"} in ${changed} file${changed === 1 ? "" : "s"}.`);
