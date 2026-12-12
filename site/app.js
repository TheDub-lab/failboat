// A minimal browser runtime for portable agent networks.
// Graphs come from public JSON; inference always comes from the visitor's router.

import {
  parsePeerUrl,
  resolveManifestEntry,
  resolveDefinitionUrl,
  validateNetwork,
  detectCycle,
  freshBudget,
  checkBudget,
} from "./peer.js";

const STORE_KEY = "failboat.byok";
const PREVIEW_KEY = "failboat.preview";
const DEFAULT_ROUTER =
  location.port === "8000" ? `${location.origin}/v1` : "http://localhost:8000/v1";

const state = {
  networks: [],
  activeIndex: 0,
  profile: loadProfile(),
  preview: localStorage.getItem(PREVIEW_KEY) === "true",
  contactedOrigins: new Set(),
  deniedOrigins: new Set(),
  loadedUrls: new Set(),
  budget: freshBudget(),
};

const $ = (id) => document.getElementById(id);
const trim = (s) => s.trim().replace(/\/+$/, "");
const baseUrl = () => trim(state.profile.routerUrl).replace(/\/v1$/, "");
const activeNetwork = () => state.networks[state.activeIndex];

function loadProfile() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORE_KEY) || "{}");
    return {
      routerUrl: saved.routerUrl || DEFAULT_ROUTER,
      apiKey: saved.apiKey || "",
    };
  } catch {
    return { routerUrl: DEFAULT_ROUTER, apiKey: "" };
  }
}

function saveProfile(profile) {
  localStorage.setItem(STORE_KEY, JSON.stringify(profile));
}

function authHeader() {
  if (!state.profile.apiKey) return null;
  return state.profile.apiKey.startsWith("Bearer ")
    ? state.profile.apiKey
    : `Bearer ${state.profile.apiKey}`;
}

// ---- publication loading -------------------------------------------------

async function loadLocalNetwork() {
  try {
    const manifestResponse = await fetch("agent-manifest.json");
    if (!manifestResponse.ok) throw new Error("manifest unavailable");
    const manifest = await manifestResponse.json();
    const entry = manifest.networks?.[0];
    if (!entry) throw new Error("manifest has no networks");

    const definitionUrl = resolveDefinitionUrl(location.href, entry.hocon);
    const response = await fetch(definitionUrl);
    if (!response.ok) throw new Error("network definition unavailable");
    const definition = await response.json();

    validateNetwork(definition, entry.front_man);
    state.networks.push({
      name: definition.metadata?.name || entry.name,
      definition,
      origin: location.origin,
      url: definitionUrl,
      source: "local",
    });
    state.activeIndex = 0;
    renderNetwork();
  } catch (error) {
    $("network-badge").textContent = "error";
    $("network-description").textContent = `Could not load agent network: ${error.message}`;
  }
}

/** Ask before contacting a third-party origin. */
function askConsent(parsed) {
  const dialog = $("consent");
  $("consent-detail").textContent =
    `Allow ${parsed.origin} to provide the network '${parsed.name}'? ` +
    `Your browser will fetch its public manifest and agent JSON. It runs on your router, not theirs.`;

  return new Promise((resolve) => {
    const allow = () => { cleanup(); dialog.close(); resolve(true); };
    const deny = () => { cleanup(); dialog.close(); resolve(false); };
    const cleanup = () => {
      $("consent-allow").removeEventListener("click", allow);
      $("consent-deny").removeEventListener("click", deny);
      dialog.removeEventListener("cancel", deny);
    };
    $("consent-allow").addEventListener("click", allow);
    $("consent-deny").addEventListener("click", deny);
    dialog.addEventListener("cancel", deny);
    dialog.showModal();
  });
}

/**
 * Load a peer network into the caller's browser.
 * No key is attached to any request sent to the peer origin.
 */
async function loadPeerNetwork(rawUrl) {
  const parsed = parsePeerUrl(rawUrl);
  // A budget belongs to one operation, not to the page's lifetime. Starting
  // it here avoids tripping the elapsed-time limit after the page has been
  // open for a while.
  state.budget = freshBudget();

  if (state.deniedOrigins.has(parsed.origin)) {
    throw new Error(`origin ${parsed.origin} was denied earlier in this session`);
  }
  if (detectCycle(state.loadedUrls, parsed.url)) {
    throw new Error(`composition cycle: '${parsed.name}' is already loaded`);
  }
  if (!(await askConsent(parsed))) {
    state.deniedOrigins.add(parsed.origin);
    throw new Error(`origin ${parsed.origin} denied by visitor`);
  }

  checkBudget(state.budget, "descend");
  checkBudget(state.budget, "fetch");
  state.budget.depth -= 1; // loading is one hop, not a nested agent invocation

  const manifestUrl = new URL("agent-manifest.json", parsed.base).href;
  const manifestResponse = await fetch(manifestUrl); // no Authorization header
  state.contactedOrigins.add(parsed.origin);
  if (!manifestResponse.ok) {
    throw new Error(
      `peer manifest returned ${manifestResponse.status} at ${manifestUrl}. ` +
      "The URL must end with the network name and the site's agent-manifest.json must be one level above it."
    );
  }
  const manifest = await manifestResponse.json();

  const entry = resolveManifestEntry(manifest, parsed.name);
  const definitionUrl = resolveDefinitionUrl(parsed.base, entry.hocon);
  if (detectCycle(state.loadedUrls, definitionUrl)) {
    throw new Error("composition cycle: definition already loaded");
  }

  checkBudget(state.budget, "fetch");
  const response = await fetch(definitionUrl); // no Authorization header
  if (!response.ok) {
    throw new Error(`peer network definition returned ${response.status}`);
  }
  const definition = await response.json();
  validateNetwork(definition, entry.front_man);

  state.loadedUrls.add(parsed.url);
  state.loadedUrls.add(definitionUrl);
  state.networks.push({
    name: definition.metadata?.name || parsed.name,
    definition,
    origin: parsed.origin,
    url: parsed.url,
    source: "peer",
  });
  state.activeIndex = state.networks.length - 1;
  renderNetwork();
  renderTrust();
  return definition;
}

function renderNetwork() {
  const network = activeNetwork();
  if (!network) return;
  const front = network.definition.tools.find(
    (t) => t.name === network.definition.metadata.front_man
  );

  const select = $("network-select");
  select.innerHTML = "";
  state.networks.forEach((entry, index) => {
    const option = document.createElement("option");
    option.value = String(index);
    option.textContent =
      index === state.activeIndex
        ? `${entry.source === "peer" ? "peer" : "local"}: ${entry.name} (active)`
        : `${entry.source === "peer" ? "peer" : "local"}: ${entry.name}`;
    select.appendChild(option);
  });
  select.value = String(state.activeIndex);

  const graph = $("graph");
  graph.innerHTML = "";
  const node = document.createElement("span");
  node.className = "node front";
  node.textContent = front.name;
  graph.appendChild(node);
  for (const ref of front.tools || []) {
    const arrow = document.createElement("span");
    arrow.className = "arrow";
    arrow.textContent = "→";
    const child = document.createElement("span");
    child.className = "node";
    child.textContent = typeof ref === "string" ? ref : ref.name || "tool";
    graph.append(arrow, child);
  }
  $("network-badge").textContent = `${network.definition.tools.length} agents`;
  $("network-description").textContent =
    `${network.definition.metadata.description} · served by ${network.origin}`;
}

// ---- inference ----------------------------------------------------------

function simulatedStream(agent, messages) {
  const question = messages.filter((m) => m.role === "user").at(-1)?.content || "";
  const words = [
    "[Preview mode — no model was called. ]",
    `The '${agent.name}' agent would answer. `,
    question ? `You said: "${question.slice(0, 90)}". ` : "",
    "Save a router profile or run Failboat locally to see a real answer.",
  ].filter(Boolean);

  return new ReadableStream({
    start(controller) {
      let index = 0;
      const push = () => {
        if (index >= words.length) {
          controller.enqueue(new TextEncoder().encode("data: [DONE]\n\n"));
          controller.close();
          return;
        }
        const chunk = {
          id: "chatcmpl-preview",
          object: "chat.completion.chunk",
          choices: [
            { index: 0, delta: { content: words[index++] }, finish_reason: null },
          ],
        };
        controller.enqueue(
          new TextEncoder().encode(`data: ${JSON.stringify(chunk)}\n\n`)
        );
        setTimeout(push, 90);
      };
      push();
    },
  });
}

async function callModel(agent, messages) {
  if (state.preview) {
    return {
      servedBy: "preview",
      reason: "simulated",
      stream: simulatedStream(agent, messages),
    };
  }

  // The router is always the caller's. A peer cannot replace it and never
  // receives the credential above.
  const base = trim(state.profile.routerUrl);
  const headers = { "Content-Type": "application/json" };
  const auth = authHeader();
  if (auth) headers.Authorization = auth;

  const body = {
    model: "auto",
    stream: true,
    messages: [{ role: "system", content: agent.instructions }, ...messages],
  };

  const response = await fetch(`${base}/chat/completions`, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(`router returned ${response.status}: ${text.slice(0, 200)}`);
  }

  return {
    servedBy: response.headers.get("X-Served-By") || "unknown",
    reason: response.headers.get("X-Failboat-Reason") || "unknown",
    stream: response.body,
  };
}

async function readStream(stream, onDelta) {
  if (!stream) throw new Error("router returned no stream");
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let full = "";
  let finished = false; // saw a finish_reason from the model

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const events = buffer.split("\n\n");
    buffer = events.pop() || "";
    for (const event of events) {
      const line = event.split("\n").find((l) => l.startsWith("data:"));
      if (!line) continue;
      const data = line.slice(5).trim();
      if (data === "[DONE]") return full;
      let parsed;
      try {
        parsed = JSON.parse(data);
      } catch {
        continue; // non-JSON keepalive
      }
      // Thrown outside the try above so a real upstream message is not swallowed.
      if (parsed.error) throw new Error(parsed.error.message || "stream error");
      const choice = parsed.choices?.[0];
      const delta = choice?.delta?.content || "";
      if (delta) {
        full += delta;
        onDelta(delta);
      }
      if (choice?.finish_reason) finished = true;
    }
  }
  // The stream closed without [DONE]. That is fine if the model already said
  // it finished; otherwise the answer was cut off and must not look complete.
  if (!finished) {
    throw new Error("The stream ended before the model finished. The answer is incomplete.");
  }
  return full;
}

function addMessage(who, className) {
  const el = document.createElement("div");
  el.className = `msg ${className}`;
  const label = document.createElement("div");
  label.className = "who";
  label.textContent = who;
  const body = document.createElement("div");
  body.className = "body";
  el.append(label, body);
  $("transcript").appendChild(el);
  $("transcript").scrollTop = $("transcript").scrollHeight;
  return body;
}

async function runNetwork(prompt) {
  const network = activeNetwork();
  if (!network) return;
  const transcript = $("transcript");
  if (transcript.querySelector(".empty")) transcript.innerHTML = "";

  addMessage("You", "user").textContent = prompt;
  state.budget = freshBudget();

  const front = network.definition.tools.find(
    (t) => t.name === network.definition.metadata.front_man
  );
  const messages = [{ role: "user", content: prompt }];
  let last = { servedBy: "unknown", reason: "unknown" };

  try {
    for (const [index, ref] of (front.tools || []).entries()) {
      checkBudget(state.budget, "invoke");
      const agent = network.definition.tools.find((t) => t.name === ref);
      if (!agent) throw new Error(`agent '${ref}' is unavailable`);
      const body = addMessage(agent.name, "agent");
      const callMessages = index === 0
        ? messages
        : [
            ...messages,
            {
              role: "user",
              content:
                `The previous agent produced this draft:\n\n"""${messages.at(-1).content}"""\n\n` +
                "Do your job on this draft. Return only your final answer.",
            },
          ];
      const call = await callModel(agent, callMessages);
      last = { servedBy: call.servedBy, reason: call.reason };
      const answer = await readStream(call.stream, (delta) => {
        body.textContent += delta;
        transcript.scrollTop = transcript.scrollHeight;
      });
      if (!answer) {
        body.textContent =
          "The selected model returned an empty response. No answer was produced.";
        throw new Error("Model returned an empty response; no answer was produced.");
      }
      body.textContent = answer;
      messages.push({ role: "assistant", content: answer });
    }
    setServed(last.servedBy, last.reason);
  } catch (error) {
    addMessage("error", "error").textContent = error.message;
    setServed("none", "error");
  } finally {
    $("send").disabled = false;
    $("send").textContent = "Send";
    renderTrust();
    refreshStatus();
  }
}

function setServed(backend, reason) {
  const el = $("served");
  el.textContent = `${backend} · ${reason}`;
  el.className = `served ${backend}`;
}

// ---- status and trust ---------------------------------------------------

function renderTrust() {
  const origins = [...state.contactedOrigins];
  $("trust-origins").textContent = origins.length ? origins.join(", ") : "none";
  $("trust-origins-mark").className = origins.length ? "warn" : "ok";
  $("trust-private").textContent = "none";
}

async function refreshStatus() {
  if (state.preview) {
    $("stat-backend").textContent = "preview";
    $("stat-reason").textContent = "simulated";
    $("stat-count").textContent = "—";
    $("stat-model").textContent = "none";
    setDot("dot-primary", null);
    setDot("dot-local", null);
    return;
  }
  const base = baseUrl();
  try {
    const status = await fetch(`${base}/status`).then((r) => r.json());
    $("stat-backend").textContent = status.last_backend;
    $("stat-reason").textContent = status.last_reason;
    $("stat-count").textContent = String(status.total_requests);
    if (status.configured?.local_model) {
      $("stat-model").textContent = status.configured.local_model;
    }
  } catch {
    $("stat-backend").textContent = "router offline";
  }

  try {
    const caps = await fetch(`${base}/capabilities`).then((r) => r.json());
    if (caps.local_model) $("stat-model").textContent = caps.local_model;
  } catch {
    // Optional endpoint.
  }

  try {
    const health = await fetch(`${base}/health`).then((r) => r.json());
    setDot("dot-primary", health.primary);
    setDot("dot-local", health.local);
  } catch {
    setDot("dot-primary", null);
    setDot("dot-local", null);
  }
}

function setDot(id, healthy) {
  const dot = $(id);
  dot.className = `dot ${healthy === true ? "ok" : healthy === false ? "bad" : "unknown"}`;
}

// ---- events -------------------------------------------------------------

$("network-select").addEventListener("change", (event) => {
  state.activeIndex = Number(event.target.value);
  renderNetwork();
});

$("peer-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const url = $("peer-url").value.trim();
  const status = $("peer-status");
  status.className = "hint";
  status.textContent = "Loading peer network…";
  try {
    await loadPeerNetwork(url);
    status.className = "hint success";
    status.textContent = `Loaded '${activeNetwork().name}' from ${activeNetwork().origin}. It is now the active network.`;
  } catch (error) {
    status.className = "hint error";
    status.textContent = `Could not load peer: ${error.message}`;
  }
});

$("byok-form").addEventListener("submit", (event) => {
  event.preventDefault();
  state.profile = {
    routerUrl: $("router-url").value || DEFAULT_ROUTER,
    apiKey: $("api-key").value,
  };
  state.preview = $("preview-mode").checked;
  saveProfile(state.profile);
  localStorage.setItem(PREVIEW_KEY, String(state.preview));
  $("byok-status").textContent = state.profile.apiKey
    ? "Profile saved. Your key is stored only in this browser's local storage."
    : "Profile saved. With no key, requests go straight to the local model.";
  $("trust-router").textContent = state.preview
    ? "no router (preview)"
    : trim(state.profile.routerUrl);
  renderTrust();
  refreshStatus();
});

$("clear-key").addEventListener("click", () => {
  state.profile.apiKey = "";
  $("api-key").value = "";
  saveProfile(state.profile);
  $("byok-status").textContent = "Key cleared. Requests will go straight to the local model.";
});

$("chat-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const prompt = $("prompt").value.trim();
  if (!prompt || !activeNetwork()) return;
  $("prompt").value = "";
  $("send").disabled = true;
  $("send").textContent = "Running…";
  await runNetwork(prompt);
});

// ---- init ---------------------------------------------------------------

const PUBLISHED_PEER = "https://thedub-lab.github.io/failboat-peer-site/transit";
const onPublishedSite = location.hostname.endsWith("github.io");
$("peer-url").placeholder = onPublishedSite ? PUBLISHED_PEER : "http://127.0.0.1:8002/transit";
if (onPublishedSite) $("peer-url").value = PUBLISHED_PEER;

$("router-url").value = state.profile.routerUrl;
$("api-key").value = state.profile.apiKey;
$("preview-mode").checked = state.preview;
$("trust-router").textContent = state.preview
  ? "no router (preview)"
  : trim(state.profile.routerUrl);
renderTrust();
loadLocalNetwork();
refreshStatus();
setInterval(refreshStatus, 10000);
