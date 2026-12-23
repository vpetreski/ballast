// The real nginx with the real nginx.conf, and behind it one program that plays all seven services and answers with the request
// it got. So this shows what a service receives, and not what the configuration seems to say. Needs Docker.
import { deepEqual, equal, match } from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";

const PORTS = {
  edge: 7410,
  dispatch: 7430,
  pulse: 7440,
  copilot: 7460,
  market: 7470,
  ledger: 7480,
  members: 7490,
};
const name = `${process.env["BALLAST_PROJECT"] ?? "ballast"}-door-${process.pid}`;
const file = (path: string) => fileURLToPath(new URL(`../${path}`, import.meta.url));
const image = (stage: string) => new RegExp(`^FROM (?:--platform=\\S+ )?(${stage}:\\S+)`, "m");
const imageOf = (stage: string) => image(stage).exec(readFileSync(file("Dockerfile"), "utf8"))?.[1] ?? "";
const docker = (...args: string[]) => execFileSync("docker", args, { encoding: "utf8" }).trim();

const SERVICES = `
  for (const port of ${JSON.stringify(Object.values(PORTS))})
    require("node:http").createServer((request, response) => {
      if (request.url === "/v1/session") response.setHeader("set-cookie", "ballast_operator=signed; HttpOnly; SameSite=strict");
      response.end(JSON.stringify({ port, method: request.method, url: request.url, headers: request.headers }));
    }).listen(port);
  process.on("SIGTERM", () => process.exit());`;

let door = "";
before(async () => {
  docker("network", "create", name);
  const aliases = Object.keys(PORTS).flatMap((service) => ["--network-alias", service]);
  const run = ["run", "--rm", "--detach", "--network", name];
  docker(...run, "--name", `${name}-services`, ...aliases, imageOf("node"), "node", "-e", SERVICES);
  const conf = `${file("nginx.conf")}:/etc/nginx/nginx.conf:ro`;
  docker(
    ...run,
    "--name",
    `${name}-nginx`,
    "--volume",
    conf,
    "--publish",
    "127.0.0.1::7400",
    imageOf("nginx"),
  );
  door = `http://${docker("port", `${name}-nginx`, "7400")}`;
  for (let n = 0; n < 100; n++) {
    const ready = await fetch(`${door}/api/edge/v1/state`).catch(() => null);
    if (ready?.ok) return;
    await new Promise((done) => setTimeout(done, 100));
  }
  throw new Error("nginx did not answer");
});
after(() => {
  for (const part of ["nginx", "services"]) docker("rm", "--force", `${name}-${part}`);
  docker("network", "rm", name);
});

const COOKIE = "ballast_operator=signed";
const ask = async (path: string, options: RequestInit = {}) => {
  const headers = { cookie: COOKIE, "sec-fetch-site": "same-origin", ...options.headers };
  const response = await fetch(`${door}/api/${path}`, { ...options, headers });
  return { response, received: (await response.json()) as { port: number; headers: Record<string, string> } };
};

test("the operator's cookie reaches the copilot and no other service", async () => {
  for (const [service, port] of Object.entries(PORTS)) {
    const { received } = await ask(`${service}/v1/anything`);
    equal(received.port, port);
    equal(received.headers["cookie"], service === "copilot" ? COOKIE : undefined, service);
  }
  const { received } = await ask("edge/v1/trips", { method: "POST", body: "{}" });
  equal(received.headers["cookie"], undefined);
});

test("signing in brings the cookie back, and a decision arrives with it", async () => {
  const entered = await ask("copilot/v1/session", { method: "POST", body: '{"password":"x"}' });
  match(entered.response.headers.get("set-cookie") ?? "", /^ballast_operator=signed; HttpOnly/);
  const { response, received } = await ask("copilot/v1/proposals/proposal-1/decision", {
    method: "POST",
    body: '{"outcome":"APPROVED"}',
  });
  equal(response.status, 200);
  deepEqual([received.port, received.headers["cookie"]], [PORTS.copilot, COOKIE]);
});

test("a page of another site cannot press anything", async () => {
  const headers = { "sec-fetch-site": "cross-site" };
  const options = { method: "POST", body: "{}", headers: { cookie: COOKIE, ...headers } };
  for (const path of ["edge/v1/trips", "copilot/v1/proposals/proposal-1/decision"]) {
    equal((await fetch(`${door}/api/${path}`, options)).status, 403);
  }
});
