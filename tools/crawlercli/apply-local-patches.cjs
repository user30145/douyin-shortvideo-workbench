const fs = require("node:fs");
const path = require("node:path");

const serverPath = path.join(
  __dirname,
  "node_modules",
  "@rlwb",
  "crawlercli",
  "dist",
  "daemon",
  "server.js",
);

if (!fs.existsSync(serverPath)) {
  console.error("CrawlerCLI runtime is missing; install dependencies first.");
  process.exit(1);
}

const original = "const MAX_CAPTURE_BODY_SIZE = 1 * 1024 * 1024;";
const patched = "const MAX_CAPTURE_BODY_SIZE = 8 * 1024 * 1024;";
const source = fs.readFileSync(serverPath, "utf8");

if (source.includes(patched)) {
  console.log("CrawlerCLI Douyin capture compatibility patch already applied.");
  process.exit(0);
}
if (!source.includes(original)) {
  console.error("CrawlerCLI capture constant changed; local patch was not applied.");
  process.exit(1);
}

fs.writeFileSync(serverPath, source.replace(original, patched), "utf8");
console.log("Applied CrawlerCLI Douyin capture compatibility patch (8 MiB).");
