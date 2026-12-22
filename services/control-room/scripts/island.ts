// Rebuilds the browser module of the physics from services/edge. With --check it changes nothing and fails if vendor/island
// is not exactly what the source gives today.
import { execFileSync } from "node:child_process";
import { cpSync, mkdtempSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../../../", import.meta.url));
const vendor = fileURLToPath(new URL("../vendor/island", import.meta.url));
const built = mkdtempSync(join(tmpdir(), "ballast-island-"));

try {
  const args = ["build", "-f", "services/edge/Dockerfile", "--target", "wasm", "--output", built, "."];
  execFileSync("docker", args, { cwd: root, stdio: "inherit" });
  if (process.argv.includes("--check")) {
    const names = new Set([...readdirSync(built), ...readdirSync(vendor)]);
    const read = (folder: string, name: string) =>
      readdirSync(folder).includes(name) ? readFileSync(join(folder, name)) : Buffer.from("missing");
    const different = [...names].filter((name) => !read(built, name).equals(read(vendor, name)));
    if (different.length > 0) {
      console.error(
        `vendor/island is not what services/edge builds: ${different.join(", ")}. Run: npm run island`,
      );
      process.exitCode = 1;
    } else console.log("vendor/island is exactly what services/edge builds");
  } else {
    cpSync(built, vendor, { recursive: true });
    console.log("vendor/island is rebuilt");
  }
} finally {
  rmSync(built, { recursive: true, force: true });
}
