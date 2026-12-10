// A minimal browser runtime for the published Failboat agent network.
// The graph comes from public JSON; inference comes from the visitor's router.

const STORE_KEY = "failboat.byok";
const PREVIEW_KEY = "failboat.preview";
const DEFAULT_ROUTER =
  location.port === "8000" ? `${location.origin}/v1` : "http://localhost:8000/v1";

const state = {
  manifest: null,
  network: null,
  profile: loadProfile(),
  preview: localStorage.getItem(PREVIEW_KEY) === "true",
};

const $ = (id) => document.getElementById(id);
const trim = (s) => s.trim().replace(/\/+$/, "");
const baseUrl = () => trim(state.profile.routerUrl).replace(/\/v1$/, "");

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

// ---- publication loading ------------------------------------------------

async function loadNetwork() {
  try {
    const manifestResponse = await fetch("agent-manifest.json");
    if (!manifestResponse.ok) throw new Error("manifest unavailable");
    const manifest = await manifestResponse.json();
    state.manifest = manifest;

    const entry = manifest.networks?.[0];
    if (!entry) throw new Error("manifest has no networks");
    const response = await fetch(entry.hocon);
    if (!response.ok) throw new Error("network definition unavailable");
    const network = await response.json();

    validate(network, entry.front_man);
    state.network = network;
    renderNetwork(network);
  } catch (error) {
    $("network-badge").textContent = "error";
    $("network-description").textContent = `Could not load agent network: ${error.message}`;
  }
}

function validate(network, expectedFront) {
  const tools = network.tools;
  if (!Array.isArray(tools) || tools.length === 0) throw new Error("no agents");
  const frontName = network.metadata?.front_man || expectedFront;
  const front = tools.find((t) => t.name === frontName);
  if (!front) throw new Error(`front agent '${frontName}' missing`);
  const names = new Set(tools.map((t) => t.name));
  for (const ref of front.tools || []) {
    if (!names.has(ref)) throw new Error(`front agent references unknown '${ref}'`);
  }
}

function renderNetwork(network) {
  const front = network.tools.find((t) => t.name === network.metadata.front_man);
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
    child.textContent = ref;
    graph.append(arrow, child);
  }
  $("network-badge").textContent = `${network.tools.length} agents`;
  $("network-description").textContent = network.metadata.description;
}

// ---- inference ----------------------------------------------------------

function simulatedStream(agent, messages) {
  const question = messages.filter((m) => m.role === "user").at(-1)?.content || "";
  const words = [
    "[Preview mode — no model was called. ]",
    `The '${agent.name}' agent would ${agent.name === "reviewer" ? "review the draft" : "answer your question"}. `,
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
      try {
        const parsed = JSON.parse(data);
        if (parsed.error) throw new Error(parsed.error.message || "stream error");
        const delta = parsed.choices?.[0]?.delta?.content || "";
        if (delta) {
          full += delta;
          onDelta(delta);
        }
      } catch (error) {
        if (error.message === "stream error") throw error;
        // Ignore non-JSON keepalive comments.
      }
    }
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
  body.textContent = "";
  el.append(label, body);
  $("transcript").appendChild(el);
  $("transcript").scrollTop = $("transcript").scrollHeight;
  return body;
}

async function runNetwork(prompt) {
  const transcript = $("transcript");
  if (transcript.querySelector(".empty")) transcript.innerHTML = "";

  const userBody = addMessage("You", "user");
  userBody.textContent = prompt;

  const front = state.network.tools.find(
    (t) => t.name === state.network.metadata.front_man
  );
  const messages = [{ role: "user", content: prompt }];
  let last = { servedBy: "unknown", reason: "unknown" };

  try {
    for (const [index, ref] of (front.tools || []).entries()) {
      const agent = state.network.tools.find((t) => t.name === ref);
      const body = addMessage(agent.name, "agent");
      // Downstream agents are told about upstream output in a user message.
      // Passing it as an assistant message makes small instruct models return
      // an empty turn (they treat the transcript as already complete).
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
    const body = addMessage("error", "error");
    body.textContent = error.message;
    setServed("none", "error");
  } finally {
    $("send").disabled = false;
    $("send").textContent = "Send";
    refreshStatus();
  }
}

function setServed(backend, reason) {
  const el = $("served");
  el.textContent = `${backend} · ${reason}`;
  el.className = `served ${backend}`;
}

// ---- status and trust ---------------------------------------------------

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
  if (!prompt || !state.network) return;
  $("prompt").value = "";
  $("send").disabled = true;
  $("send").textContent = "Running…";
  await runNetwork(prompt);
});

// ---- init ---------------------------------------------------------------

$("router-url").value = state.profile.routerUrl;
$("api-key").value = state.profile.apiKey;
$("preview-mode").checked = state.preview;
$("trust-router").textContent = state.preview
  ? "no router (preview)"
  : trim(state.profile.routerUrl);
loadNetwork();
refreshStatus();
setInterval(refreshStatus, 10000);
