// Pure helpers for the peer-site protocol. Shared by the browser runtime and
// the Node tests, so resolution and safety rules can be checked without a DOM.

/** Limits that keep composition bounded in a browser tab. */
export const LIMITS = Object.freeze({
  maxDepth: 2,
  maxInvocations: 6,
  maxRemoteFetches: 4,
  maxElapsedMs: 120_000,
});

/**
 * A peer network URL's last path component is the network name; the preceding
 * path is the site base whose agent-manifest.json is fetched.
 */
export function parsePeerUrl(raw) {
  let url;
  try {
    url = new URL(raw);
  } catch {
    throw new Error("peer link must be a valid URL");
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new Error("peer link must use http or https");
  }
  const parts = url.pathname.split("/").filter(Boolean);
  if (parts.length === 0) {
    throw new Error("peer link must end with a network name");
  }
  const name = decodeURIComponent(parts.at(-1));
  const basePath = parts.slice(0, -1).join("/");
  const base = new URL(`${url.origin}/${basePath}${basePath ? "/" : ""}`).href;
  return { name, base, origin: url.origin, url: url.href };
}

/** A name must match exactly; never fall back to another published network. */
export function resolveManifestEntry(manifest, name) {
  const entries = Array.isArray(manifest?.networks) ? manifest.networks : [];
  const entry = entries.find((candidate) => candidate.name === name);
  if (!entry) {
    throw new Error(`peer manifest has no network named '${name}'`);
  }
  if (!entry.hocon) {
    throw new Error(`peer network '${name}' has no definition location`);
  }
  return entry;
}

/** The manifest's hocon value may be relative or absolute. */
export function resolveDefinitionUrl(base, hocon) {
  return new URL(hocon, base).href;
}

/** Validate the published, data-only agent graph before running anything. */
export function validateNetwork(network, expectedFront) {
  const tools = network?.tools;
  if (!Array.isArray(tools) || tools.length === 0) {
    throw new Error("network has no agents");
  }
  const frontName = network.metadata?.front_man || expectedFront;
  const names = new Set();
  for (const tool of tools) {
    if (!tool.name || typeof tool.name !== "string") {
      throw new Error("network has an agent without a name");
    }
    if (names.has(tool.name)) {
      throw new Error(`duplicate agent '${tool.name}'`);
    }
    names.add(tool.name);
  }
  if (!names.has(frontName)) {
    throw new Error(`front agent '${frontName}' is missing`);
  }
  for (const tool of tools) {
    for (const ref of tool.tools || []) {
      const name = typeof ref === "string" ? ref : ref?.name;
      if (name && !names.has(name) && !/^https?:\/\//.test(name)) {
        throw new Error(`agent '${tool.name}' references unknown '${name}'`);
      }
    }
  }
  return network;
}

/** Detect a composition cycle before loading a peer again. */
export function detectCycle(loadedUrls, url) {
  return loadedUrls.has(url);
}

/** Fresh per-request budget. */
export function freshBudget() {
  return {
    depth: 0,
    invocations: 0,
    remoteFetches: 0,
    startedAt: Date.now(),
  };
}

/**
 * Charge one unit of work and fail closed when a limit is exceeded.
 * `kind` is one of: "fetch", "invoke", "descend".
 */
export function checkBudget(budget, kind, limits = LIMITS, now = Date.now()) {
  if (now - budget.startedAt > limits.maxElapsedMs) {
    throw new Error("execution budget exceeded: elapsed time");
  }
  if (kind === "fetch") {
    budget.remoteFetches += 1;
    if (budget.remoteFetches > limits.maxRemoteFetches) {
      throw new Error("execution budget exceeded: remote fetches");
    }
  } else if (kind === "invoke") {
    budget.invocations += 1;
    if (budget.invocations > limits.maxInvocations) {
      throw new Error("execution budget exceeded: agent invocations");
    }
  } else if (kind === "descend") {
    budget.depth += 1;
    if (budget.depth > limits.maxDepth) {
      throw new Error("execution budget exceeded: composition depth");
    }
  } else {
    throw new Error(`unknown budget kind '${kind}'`);
  }
  return budget;
}
