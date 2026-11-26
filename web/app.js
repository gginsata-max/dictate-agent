let activeSessionId = null;
let isRecording = false;

const $ = (id) => document.getElementById(id);

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

function setupTabs() {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(btn.dataset.tab).classList.add("active");
    });
  });
}

async function loadInitial() {
  const health = await api("/api/health");
  $("healthBadge").textContent = health.ok ? `Hazır (${health.stt_model})` : "Hata";
  const cfg = await api("/api/config");
  $("modelConfig").textContent = `Hızlı: ${cfg.llm.fast_model}\nSentez: ${cfg.llm.synthesis_model}\nDenetçi: ${cfg.llm.evaluator_model}`;
  await refreshSessions();
  await refreshMemories();
  await refreshVisions();
  const kb = await api("/api/knowledge");
  renderKnowledge(kb);
}

async function refreshSessions() {
  const sessions = await api("/api/sessions");
  const el = $("sessionsList");
  el.innerHTML = "";
  sessions.forEach((s) => {
    const div = document.createElement("div");
    div.className = "list-item";
    const sc = s.latest_score != null ? ` (${s.latest_score}/15)` : "";
    div.textContent = `#${s.id} ${s.title}${sc}`;
    div.onclick = () => loadSession(s.id);
    el.appendChild(div);
  });
}

async function loadSession(id) {
  const detail = await api(`/api/sessions/${id}`);
  activeSessionId = id;
  $("chatLog").textContent = detail.messages.map((m) => `[${m.role}]: ${m.content}`).join("\n\n");
  if (detail.final_outputs.length) {
    $("finalOutput").value = detail.final_outputs[0].content;
    $("scoreBadge").textContent = `${detail.final_outputs[0].score_total}/15`;
  }
  renderAgentsAndEval(detail.agent_runs, detail.evaluations[0]);
}

function renderAgentsAndEval(runs = [], ev = null) {
  $("evaluationCard").textContent = ev
    ? `Puan: ${ev.total_score}/15 — ${ev.tier_label}\nSapma: ${ev.drift_detected}\nİstenen: ${ev.desired_outcome}\nTahmin: ${ev.predicted_outcome}\nAlt Puanlar: ${JSON.stringify(ev.sub_scores)}\nEksikler: ${JSON.stringify(ev.missing_details)}`
    : "Henüz değerlendirme yok.";
  const grid = $("agentRunsList");
  grid.innerHTML = "";
  runs.forEach((r) => {
    const card = document.createElement("div");
    card.className = "card";
    card.textContent = `${r.agent_name} (${r.status}, ${r.duration_ms}ms)\nAraçlar: ${(r.tools_used || []).join(", ")}\n${JSON.stringify(r.output, null, 2)}`;
    grid.appendChild(card);
  });
}

async function refreshMemories(q = "") {
  const url = q ? `/api/memories/search?q=${encodeURIComponent(q)}` : "/api/memories";
  const items = await api(url);
  const el = $("memoriesList");
  el.innerHTML = "";
  items.forEach((m) => {
    const d = document.createElement("div");
    d.className = "card";
    d.textContent = `[${m.domain}/${m.category}] ${m.title}\n${m.content}`;
    el.appendChild(d);
  });
}

async function refreshVisions() {
  const items = await api("/api/visions");
  const el = $("visionsList");
  el.innerHTML = "";
  items.forEach((v) => {
    const d = document.createElement("div");
    d.className = "card";
    d.textContent = `[${v.scope}] ${v.title}\n${v.statement}`;
    el.appendChild(d);
  });
}

function renderKnowledge(kb) {
  const el = $("knowledgeList");
  el.innerHTML = "";
  ["workflows", "rules", "skills"].forEach((kind) => {
    (kb[kind] || []).forEach((doc) => {
      const c = document.createElement("div");
      c.className = "card";
      c.textContent = `[${kind.toUpperCase()}] ${doc.id} (${doc.domain})\n${doc.body}`;
      el.appendChild(c);
    });
  });
}

$("processBtn").onclick = async () => {
  const text = $("dictateInput").value.trim();
  if (!text) return;
  $("liveStatus").textContent = "Paralel alt-ajanlar ve 0-15 değerlendirme çalışıyor...";
  const res = await api("/api/dictate/process", {
    method: "POST",
    body: JSON.stringify({
      text,
      session_id: activeSessionId,
      mode: $("modeSelect").value,
      project_path: $("projectPath").value.trim() || null,
    }),
  });
  activeSessionId = res.session_id;
  $("finalOutput").value = res.final_output.content;
  $("scoreBadge").textContent = `${res.evaluation.total_score}/15`;
  $("liveStatus").textContent = res.copied_to_clipboard ? "Tamamlandı ve panoya kopyalandı!" : "Tamamlandı.";
  await loadSession(activeSessionId);
  await refreshSessions();
};

$("sendChatBtn").onclick = async () => {
  const text = $("chatInput").value.trim();
  if (!text || !activeSessionId) return;
  $("chatInput").value = "";
  const res = await api(`/api/sessions/${activeSessionId}/chat`, {
    method: "POST",
    body: JSON.stringify({ text }),
  });
  $("finalOutput").value = res.final_output.content;
  await loadSession(activeSessionId);
};

$("copyBtn").onclick = async () => {
  const text = $("finalOutput").value.trim();
  if (!text) return;
  await api("/api/clipboard/copy", { method: "POST", body: JSON.stringify({ text }) });
  $("liveStatus").textContent = "Panoya kopyalandı!";
};

$("newSessionBtn").onclick = async () => {
  const s = await api("/api/sessions", { method: "POST", body: JSON.stringify({ title: "Yeni Oturum" }) });
  activeSessionId = s.id;
  $("dictateInput").value = "";
  $("chatLog").textContent = "";
  $("finalOutput").value = "";
  await refreshSessions();
};

$("micBtn").onclick = async () => {
  const res = await api("/api/dictate/toggle", { method: "POST" });
  isRecording = res.recording;
  $("micBtn").textContent = isRecording ? "Mikrofonu Durdur" : "Mikrofon Başlat";
  $("micBtn").className = isRecording ? "btn danger" : "btn primary";
};

$("memSearchBtn").onclick = () => refreshMemories($("memSearch").value.trim());
$("addVisionBtn").onclick = async () => {
  const title = $("visionTitle").value.trim();
  const statement = $("visionStmt").value.trim();
  if (!title || !statement) return;
  await api("/api/visions", { method: "POST", body: JSON.stringify({ title, statement }) });
  $("visionTitle").value = "";
  $("visionStmt").value = "";
  await refreshVisions();
};

function connectWS() {
  const proto = location.protocol === "https:" ? "wss://" : "ws://";
  const ws = new WebSocket(`${proto}${location.host}/ws/live`);
  ws.onmessage = (e) => {
    const msg = JSON.parse(e.data);
    if (msg.event === "stt_chunk") $("dictateInput").value = msg.data.full_text;
    if (msg.event === "subagent_done") $("liveStatus").textContent = `Alt-ajan: ${msg.data.agent_name} (${msg.data.duration_ms}ms)`;
    if (msg.event === "evaluation_done") $("scoreBadge").textContent = `${msg.data.evaluation.total_score}/15`;
  };
  ws.onclose = () => setTimeout(connectWS, 1500);
}

setupTabs();
loadInitial();
connectWS();
