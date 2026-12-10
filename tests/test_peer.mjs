import test from "node:test";
import assert from "node:assert/strict";

import {
  parsePeerUrl,
  resolveManifestEntry,
  resolveDefinitionUrl,
  validateNetwork,
  detectCycle,
  freshBudget,
  checkBudget,
  LIMITS,
} from "../site/peer.js";

const network = {
  metadata: { name: "transit", front_man: "dispatcher" },
  tools: [
    { name: "dispatcher", instructions: "delegate", tools: ["scheduler"] },
    { name: "scheduler", instructions: "answer", tools: [] },
  ],
};

test("parsePeerUrl derives site base from the final path component", () => {
  assert.deepEqual(parsePeerUrl("http://127.0.0.1:8002/transit"), {
    name: "transit",
    base: "http://127.0.0.1:8002/",
    origin: "http://127.0.0.1:8002",
    url: "http://127.0.0.1:8002/transit",
  });
  assert.equal(
    parsePeerUrl("https://peer.example/agents/transit").base,
    "https://peer.example/agents/"
  );
});

test("parsePeerUrl rejects non-http and pathless links", () => {
  assert.throws(() => parsePeerUrl("ftp://peer.example/transit"), /http or https/);
  assert.throws(() => parsePeerUrl("not a url"), /valid URL/);
  assert.throws(() => parsePeerUrl("https://peer.example"), /network name/);
});

test("manifest resolution requires an exact name match", () => {
  const manifest = { networks: [{ name: "transit", hocon: "transit.network.json" }] };
  assert.equal(resolveManifestEntry(manifest, "transit").hocon, "transit.network.json");
  assert.throws(() => resolveManifestEntry(manifest, "Transit"), /no network named/);
  assert.throws(() => resolveManifestEntry(manifest, "rail"), /no network named/);
  assert.throws(() => resolveManifestEntry({ networks: [{ name: "x" }] }, "x"), /no definition location/);
});

test("definition URLs may be relative or absolute", () => {
  assert.equal(
    resolveDefinitionUrl("https://peer.example/agents/", "transit.network.json"),
    "https://peer.example/agents/transit.network.json"
  );
  assert.equal(
    resolveDefinitionUrl("https://peer.example/", "https://cdn.example/n.json"),
    "https://cdn.example/n.json"
  );
});

test("validateNetwork rejects malformed graphs", () => {
  assert.equal(validateNetwork(network, "dispatcher"), network);
  assert.throws(() => validateNetwork({ tools: [] }, "x"), /no agents/);
  const noFront = structuredClone(network);
  delete noFront.metadata.front_man;
  assert.throws(() => validateNetwork(noFront, "missing"), /front agent/);
  const broken = structuredClone(network);
  broken.tools[0].tools = ["unknown"];
  assert.throws(() => validateNetwork(broken, "dispatcher"), /unknown/);
  const duplicate = structuredClone(network);
  duplicate.tools[1].name = "dispatcher";
  assert.throws(() => validateNetwork(duplicate, "dispatcher"), /duplicate/);
});

test("cycle detection blocks loading the same peer twice", () => {
  const loaded = new Set(["http://peer.example/transit"]);
  assert.equal(detectCycle(loaded, "http://peer.example/transit"), true);
  assert.equal(detectCycle(loaded, "http://peer.example/rail"), false);
});

test("a fresh budget resets elapsed time for a new operation", () => {
  const stale = freshBudget();
  const muchLater = stale.startedAt + LIMITS.maxElapsedMs + 1000;
  assert.throws(() => checkBudget(stale, "fetch", LIMITS, muchLater), /elapsed time/);

  const fresh = freshBudget();
  assert.doesNotThrow(() => checkBudget(fresh, "fetch", LIMITS, fresh.startedAt));
});

test("budget stops over-budget invocations, fetches, and timeouts", () => {
  const budget = freshBudget();
  for (let i = 0; i < LIMITS.maxInvocations; i++) checkBudget(budget, "invoke");
  assert.throws(() => checkBudget(budget, "invoke"), /agent invocations/);

  const fetches = freshBudget();
  for (let i = 0; i < LIMITS.maxRemoteFetches; i++) checkBudget(fetches, "fetch");
  assert.throws(() => checkBudget(fetches, "fetch"), /remote fetches/);

  const depth = freshBudget();
  for (let i = 0; i < LIMITS.maxDepth; i++) checkBudget(depth, "descend");
  assert.throws(() => checkBudget(depth, "descend"), /composition depth/);

  const timed = freshBudget();
  assert.throws(
    () => checkBudget(timed, "invoke", LIMITS, timed.startedAt + LIMITS.maxElapsedMs + 1),
    /elapsed time/
  );
});
