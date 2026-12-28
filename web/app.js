(() => {
  const state = {
    config: null,
    conversations: [],
    folders: [],
    currentConvId: null,
    messages: [],
    artifacts: [],
    documents: [],
    activeArtifact: null,
    artifactView: "code",
    abortCtrl: null,
  };

  const $ = (id) => document.getElementById(id);

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => el.classList.add("hidden"), 2600);
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  // Refined muted syntax highlighter (operates strictly on already-HTML-escaped text — zero XSS risk, zero harsh neon)
  function highlightCode(escapedCode) {
    const stash = [];
    const hold = (cls, match) => {
      const id = stash.length;
      stash.push(`<span class="${cls}">${match}</span>`);
      return `\u0001HL${id}\u0002`;
    };
    let out = escapedCode
      // Comments (Python #, SQL --, JS //)
      .replace(/(^|\n)([ \t]*(?:#|\/\/|--).*?)(?=\n|$)/g, (_, p, c) => `${p}${hold("tok-com", c)}`)
      // Strings (double & single — matched after escapeHtml entities)
      .replace(/(&quot;(?:\\.|(?!&quot;).)*?&quot;|&#39;(?:\\.|(?!&#39;).)*?&#39;)/g, (s) => hold("tok-str", s))
      // Decorators & SQL/Python types
      .replace(/(@[a-zA-Z_][a-zA-Z0-9_]*|\b(?:int|str|float|bool|list|dict|set|tuple|None|True|False|NULL|VARCHAR|DECIMAL|INT|DATE|TEXT|JSON)\b)/g, (t) => hold("tok-type", t))
      // Keywords (Python, SQL, JS)
      .replace(/\b(def|class|return|import|from|if|elif|else|for|while|try|except|finally|with|as|async|await|const|let|var|function|SELECT|FROM|WHERE|JOIN|LEFT|RIGHT|ON|GROUP|BY|ORDER|DESC|ASC|LIMIT|WITH|ROUND|SUM|AVG|COUNT|OVER|PARTITION|ROWS|BETWEEN|PRECEDING|AND|OR|NOT|NULLIF|CASE|WHEN|THEN|END|CREATE|TABLE)\b/g, (k) => hold("tok-kw", k))
      // Numbers
      .replace(/\b\d+(?:\.\d+)?\b/g, (n) => hold("tok-num", n));
    return out.replace(/\u0001HL(\d+)\u0002/g, (_, idx) => stash[Number(idx)]);
  }

  // XSS-safe Markdown renderer (supports headings, fenced code, inline code, tables, lists, blockquotes, bold/italic)
  function renderMarkdown(md) {
    const codeBlocks = [];
    let safe = escapeHtml(md).replace(/```([a-zA-Z0-9_+-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
      const idx = codeBlocks.length;
      const body = lang.toLowerCase() === "html" || lang.toLowerCase() === "svg" ? code : highlightCode(code);
      codeBlocks.push(`<pre><code class="lang-${lang}">${body}</code></pre>`);
      return `@@CODEBLOCK_${idx}@@`;
    });

    // Tables
    safe = safe.replace(/(?:^|\n)((?:\|.*\|\n)+\|[-| :]+\|\n(?:\|.*\|(?:\n|$))+)/g, (block) => {
      const rows = block.trim().split("\n").filter((r) => !/^\|[\s\-:|]+\|$/.test(r.trim()));
      const htmlRows = rows.map((row, ri) => {
        const tag = ri === 0 ? "th" : "td";
        const cells = row.trim().replace(/^\||\|$/g, "").split("|").map((c) => `<${tag}>${c.trim()}</${tag}>`).join("");
        return `<tr>${cells}</tr>`;
      }).join("");
      return `\n<table>${htmlRows}</table>\n`;
    });

    safe = safe
      .replace(/^### (.*)$/gm, "<h3>$1</h3>")
      .replace(/^## (.*)$/gm, "<h2>$1</h2>")
      .replace(/^# (.*)$/gm, "<h1>$1</h1>")
      .replace(/^&gt; (.*)$/gm, "<blockquote>$1</blockquote>")
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/\*(.+?)\*/g, "<em>$1</em>")
      .replace(/`([^`\n]+)`/g, "<code>$1</code>")
      .replace(/^- (.*)$/gm, "<li>$1</li>");

    safe = safe.replace(/(<li>[\s\S]*?<\/li>(?:\n<li>[\s\S]*?<\/li>)*)/g, "<ul>$1</ul>");
    safe = safe
      .split(/\n{2,}/)
      .map((chunk) => {
        const trimmed = chunk.trim();
        if (!trimmed || /^<(h[1-3]|ul|table|blockquote|pre)/.test(trimmed) || /^@@CODEBLOCK_\d+@@$/.test(trimmed)) {
          return trimmed;
        }
        return `<p>${trimmed.replace(/\n/g, "<br/>")}</p>`;
      })
      .join("\n");

    return safe.replace(/@@CODEBLOCK_(\d+)@@/g, (_, idx) => codeBlocks[Number(idx)]);
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ error: res.statusText }));
      throw new Error(err.error || res.statusText);
    }
    return res.json();
  }

  function populateModels() {
    const prov = $("providerSelect").value;
    const models = state.config?.models?.[prov] || [];
    $("modelSelect").innerHTML = models.map((m) => `<option value="${m.id}">${escapeHtml(m.label)}</option>`).join("");
  }

  function renderStats(stats) {
    if (!stats) return;
    $("statsMini").textContent = `${stats.conversations} chats · ${stats.total_tokens.toLocaleString()} tok · $${stats.total_cost_usd.toFixed(4)}`;
  }

  function renderFolders() {
    const sel = $("folderFilter");
    const current = sel.value;
    sel.innerHTML = `<option value="">All Folders</option>` + state.folders.map((f) => `<option value="${f.id}">${escapeHtml(f.name)}</option>`).join("");
    sel.value = current;
  }

  function renderConvList() {
    const el = $("convList");
    if (!state.conversations.length) {
      el.innerHTML = `<div style="font-size:12.5px;color:var(--muted);padding:12px 6px;text-align:center;">No conversations yet.</div>`;
      return;
    }
    el.innerHTML = state.conversations.map((c) => `
      <div class="conv-item ${c.id === state.currentConvId ? "active" : ""}" data-id="${c.id}">
        <span class="conv-title">${c.pinned ? "📌 " : ""}${escapeHtml(c.title)}</span>
        <span class="conv-actions">
          <button data-act="pin" data-id="${c.id}" title="Pin/Unpin">📌</button>
          <button data-act="rename" data-id="${c.id}" title="Rename">✎</button>
          <button data-act="del" data-id="${c.id}" title="Delete">🗑</button>
        </span>
      </div>
    `).join("");

    el.querySelectorAll(".conv-item").forEach((row) => {
      row.addEventListener("click", async (e) => {
        const btn = e.target.closest("button");
        if (btn) {
          e.stopPropagation();
          const id = btn.dataset.id;
          const act = btn.dataset.act;
          if (act === "del") {
            await api(`/api/conversations/${id}`, { method: "DELETE" });
            if (state.currentConvId === id) resetToWelcome();
            await refreshSidebar();
          } else if (act === "pin") {
            const conv = state.conversations.find((x) => x.id === id);
            await api(`/api/conversations/${id}`, { method: "PATCH", body: JSON.stringify({ pinned: conv.pinned ? 0 : 1 }) });
            await refreshSidebar();
          } else if (act === "rename") {
            const conv = state.conversations.find((x) => x.id === id);
            const next = prompt("Rename conversation:", conv.title);
            if (next && next.trim()) {
              await api(`/api/conversations/${id}`, { method: "PATCH", body: JSON.stringify({ title: next.trim() }) });
              await refreshSidebar();
            }
          }
          return;
        }
        await loadConversation(row.dataset.id);
        $("sidebar").classList.remove("open");
      });
    });
  }

  function renderDocStrip() {
    const strip = $("docStrip");
    if (!state.documents.length) {
      strip.classList.add("hidden");
      strip.innerHTML = "";
      return;
    }
    strip.classList.remove("hidden");
    strip.innerHTML = `<span style="color:var(--muted);font-weight:600;">Context:</span>` +
      state.documents.map((d) => `<span class="doc-chip">📄 ${escapeHtml(d.filename)} <button data-del-doc="${d.id}" style="border:none;background:none;color:inherit;cursor:pointer;">×</button></span>`).join("");
    strip.querySelectorAll("[data-del-doc]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/api/documents/${btn.dataset.delDoc}`, { method: "DELETE" });
        await refreshDocs();
        showToast("Document removed.");
      });
    });
  }

  function renderMessages() {
    const wrap = $("messages");
    $("welcomeScreen").classList.toggle("hidden", state.messages.length > 0);
    wrap.innerHTML = state.messages.map((m, idx) => {
      const warnHtml = (m.warnings || []).map((w) => `<div class="warn-banner">⚠️ ${escapeHtml(w)}</div>`).join("");
      const memSavedHtml = (m.memories_saved || []).length
        ? `<div class="mem-banner">◈ Saved to Memory: ${m.memories_saved.map((x) => escapeHtml(x.content)).join(" · ")}</div>`
        : "";
      const toolHtml = m.role === "assistant" && (m.tool_runs || []).length
        ? `<div class="tool-strip">${m.tool_runs.map((t) => `<span class="tool-chip ${t.ok ? "" : "fail"}">⚙ <strong>${escapeHtml(t.tool)}</strong> ${t.duration_ms || 0}ms ${t.ok ? "✓" : "✗"}</span>`).join("")}</div>`
        : "";
      const citHtml = m.role === "assistant" && (m.citations || []).length
        ? `<div class="citations-bar">${m.citations.map((c) => `<span class="cit-chip" title="${escapeHtml(c.snippet || "")}">[${escapeHtml(c.filename)} · ${escapeHtml(c.lines)}]</span>`).join("")}</div>`
        : "";
      const qualityHtml = m.role === "assistant" && m.quality
        ? `<span class="quality-chip grade-${escapeHtml(m.quality.grade)}" title="${escapeHtml((m.quality.notes || []).join(" | ") || "All quality checks passed")}">Q:${escapeHtml(m.quality.grade)} ${Math.round(m.quality.score * 100)}%</span>`
        : "";
      const metaHtml = m.role === "assistant"
        ? `<div class="msg-meta">
             ${qualityHtml}
             <span>${escapeHtml(m.model || "")} · ${(m.input_tokens || 0) + (m.output_tokens || 0)} tok · ${m.latency_ms || 0} ms · $${(m.cost_usd || 0).toFixed(5)}</span>
             <button data-fb="1" data-mid="${m.id}" class="${m.feedback === 1 ? "active-fb" : ""}">👍</button>
             <button data-fb="-1" data-mid="${m.id}" class="${m.feedback === -1 ? "active-fb" : ""}">👎</button>
             <button data-copy="${idx}">Copy</button>
             ${m.id ? `<button data-fork="${m.id}">⑂ Branch</button>` : ""}
             ${idx === state.messages.length - 1 && m.id ? `<button data-regen="${m.id}">↻ Regen</button>` : ""}
           </div>`
        : `<div class="msg-meta"><button data-copy="${idx}">Copy</button></div>`;
      return `
        <div class="msg ${m.role}">
          ${warnHtml}
          ${memSavedHtml}
          ${toolHtml}
          <div class="msg-bubble">${m.role === "assistant" ? renderMarkdown(m.content) : escapeHtml(m.content).replace(/\n/g, "<br/>")}</div>
          ${citHtml}
          ${metaHtml}
        </div>
      `;
    }).join("");

    wrap.querySelectorAll("[data-copy]").forEach((b) => {
      b.addEventListener("click", () => {
        navigator.clipboard.writeText(state.messages[Number(b.dataset.copy)].content);
        showToast("Copied to clipboard.");
      });
    });
    wrap.querySelectorAll("[data-fb]").forEach((b) => {
      b.addEventListener("click", async () => {
        const mid = b.dataset.mid;
        const rating = Number(b.dataset.fb);
        await api(`/api/messages/${mid}/feedback`, { method: "POST", body: JSON.stringify({ rating }) });
        const target = state.messages.find((x) => x.id === mid);
        if (target) target.feedback = rating;
        renderMessages();
        showToast(rating === 1 ? "Thanks for the positive feedback!" : "Flagged for review.");
      });
    });
    wrap.querySelectorAll("[data-fork]").forEach((b) => {
      b.addEventListener("click", async () => {
        const branched = await api(`/api/conversations/${state.currentConvId}/fork`, {
          method: "POST", body: JSON.stringify({ message_id: b.dataset.fork }),
        });
        await refreshSidebar();
        await loadConversation(branched.id);
        showToast("Created conversation branch.");
      });
    });
    wrap.querySelectorAll("[data-regen]").forEach((b) => {
      b.addEventListener("click", async () => {
        const prevUser = [...state.messages].reverse().find((m) => m.role === "user");
        if (prevUser) await sendMessage(prevUser.content, prevUser.id);
      });
    });

    $("chatScroll").scrollTop = $("chatScroll").scrollHeight;
  }

  function renderArtifacts(openPanel = false) {
    $("artifactCount").textContent = state.artifacts.length;
    if (openPanel && state.artifacts.length) $("artifactPanel").classList.remove("hidden");
    const picker = $("artifactPicker");
    picker.innerHTML = state.artifacts.map((a) => `
      <button class="art-pill ${state.activeArtifact?.id === a.id ? "active" : ""}" data-aid="${a.id}">
        ${escapeHtml(a.title)}
      </button>
    `).join("");
    picker.querySelectorAll(".art-pill").forEach((b) => {
      b.addEventListener("click", () => {
        state.activeArtifact = state.artifacts.find((x) => x.id === b.dataset.aid);
        state.artifactView = ["html", "svg"].includes(state.activeArtifact.kind) ? "preview" : "code";
        renderArtifacts();
      });
    });

    const art = state.activeArtifact || state.artifacts[0];
    if (!art) {
      $("artifactTitle").textContent = "Artifacts";
      $("artifactMeta").textContent = "Code, HTML, SVG & JSON blocks appear here";
      $("artifactCode").querySelector("code").textContent = "";
      $("artifactPreview").classList.add("hidden");
      $("artifactCode").classList.remove("hidden");
      return;
    }
    state.activeArtifact = art;
    $("artifactTitle").textContent = art.title;
    $("artifactMeta").textContent = `${art.kind.toUpperCase()} · ${art.language}`;
    const codeEl = $("artifactCode").querySelector("code");
    const rawArtEsc = escapeHtml(art.content);
    codeEl.innerHTML = ["html", "svg"].includes(art.language) ? rawArtEsc : highlightCode(rawArtEsc);
    const canPreview = ["html", "svg"].includes(art.kind);
    if (canPreview && state.artifactView === "preview") {
      $("artifactPreview").srcdoc = art.kind === "svg"
        ? `<!DOCTYPE html><html><body style="display:grid;place-items:center;height:100vh;margin:0;background:#0f172a;">${art.content}</body></html>`
        : art.content;
      $("artifactPreview").classList.remove("hidden");
      $("artifactCode").classList.add("hidden");
    } else {
      $("artifactPreview").classList.add("hidden");
      $("artifactCode").classList.remove("hidden");
    }
  }

  function resetToWelcome() {
    state.currentConvId = null;
    state.messages = [];
    state.artifacts = [];
    state.activeArtifact = null;
    renderMessages();
    renderArtifacts();
    refreshDocs();
  }

  async function refreshSidebar() {
    const q = encodeURIComponent($("searchInput").value.trim());
    const fid = encodeURIComponent($("folderFilter").value);
    const [convs, folders, stats] = await Promise.all([
      api(`/api/conversations?q=${q}&folder_id=${fid}`),
      api("/api/folders"),
      api("/api/stats"),
    ]);
    state.conversations = convs.conversations;
    state.folders = folders.folders;
    renderFolders();
    renderConvList();
    renderStats(stats);
  }

  async function refreshDocs() {
    const url = state.currentConvId ? `/api/documents?conversation_id=${state.currentConvId}` : "/api/documents";
    const data = await api(url);
    state.documents = data.documents;
    renderDocStrip();
    $("docsList").innerHTML = state.documents.length
      ? state.documents.map((d) => `
          <div class="doc-row">
            <span>📄 <strong>${escapeHtml(d.filename)}</strong> (${d.chunk_count} chunks · ${d.file_type})</span>
            <button class="ghost-btn sm" data-mdel="${d.id}">Remove</button>
          </div>`).join("")
      : `<div style="font-size:12.5px;color:var(--muted);">No uploaded documents yet.</div>`;
    $("docsList").querySelectorAll("[data-mdel]").forEach((b) => {
      b.addEventListener("click", async () => {
        await api(`/api/documents/${b.dataset.mdel}`, { method: "DELETE" });
        await refreshDocs();
      });
    });
  }

  async function loadConversation(convId) {
    const conv = await api(`/api/conversations/${convId}`);
    state.currentConvId = conv.id;
    state.messages = conv.messages;
    state.artifacts = conv.artifacts;
    state.activeArtifact = conv.artifacts[0] || null;
    state.documents = conv.documents;
    $("personaSelect").value = conv.persona_id || "general";
    $("providerSelect").value = conv.provider || "offline";
    populateModels();
    $("modelSelect").value = conv.model || $("modelSelect").value;
    renderConvList();
    renderMessages();
    renderDocStrip();
    renderArtifacts();
  }

  async function sendMessage(text, editFromMessageId = null) {
    const trimmed = text.trim();
    if (!trimmed) return;
    $("promptInput").value = "";
    $("promptInput").style.height = "auto";
    $("sendBtn").classList.add("hidden");
    $("stopBtn").classList.remove("hidden");

    const draftAssistant = { id: null, role: "assistant", content: "", citations: [], warnings: [], tool_runs: [], quality: null, provider: $("providerSelect").value, model: $("modelSelect").value };
    if (editFromMessageId) {
      const idx = state.messages.findIndex((m) => m.id === editFromMessageId);
      if (idx >= 0) state.messages = state.messages.slice(0, idx);
    }
    state.messages.push({ id: null, role: "user", content: trimmed, warnings: [], memories_saved: [] });
    state.messages.push(draftAssistant);
    renderMessages();

    state.abortCtrl = new AbortController();
    try {
      const res = await fetch("/api/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: state.abortCtrl.signal,
        body: JSON.stringify({
          conversation_id: state.currentConvId,
          message: trimmed,
          provider: $("providerSelect").value,
          model: $("modelSelect").value,
          persona_id: $("personaSelect").value,
          temperature: Number($("tempSlider").value),
          redact_pii: $("redactPiiToggle").checked,
          agent_mode: $("agentModeToggle") ? $("agentModeToggle").checked : true,
          edit_from_message_id: editFromMessageId,
        }),
      });
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split("\n\n");
        buffer = frames.pop() || "";

        for (const frame of frames) {
          const evLine = frame.split("\n").find((l) => l.startsWith("event:"));
          const dataLine = frame.split("\n").find((l) => l.startsWith("data:"));
          if (!evLine || !dataLine) continue;
          const ev = evLine.slice(6).trim();
          const data = JSON.parse(dataLine.slice(5).trim());

          if (ev === "meta") {
            state.currentConvId = data.conversation_id;
            const userIdx = state.messages.length - 2;
            state.messages[userIdx] = { ...data.user_message, memories_saved: data.memories_saved || [] };
            draftAssistant.warnings = data.warnings || [];
            draftAssistant.citations = data.citations || [];
            if (data.context_budget && $("ctxPill")) {
              $("ctxPill").textContent = `CTX ${data.context_budget.utilization_pct}%`;
              $("ctxPill").title = `${data.context_budget.total_input_tokens} / ${data.context_budget.model_window} tokens`;
            }
            if ((data.memories_saved || []).length) {
              showToast(`◈ Saved ${data.memories_saved.length} memory item(s)`);
            }
          } else if (ev === "tool") {
            draftAssistant.tool_runs.push(data);
            renderMessages();
          } else if (ev === "quality") {
            draftAssistant.quality = data;
            renderMessages();
          } else if (ev === "token") {
            draftAssistant.content += data.delta;
            renderMessages();
          } else if (ev === "artifact") {
            state.artifacts.unshift(data);
            state.activeArtifact = data;
            state.artifactView = ["html", "svg"].includes(data.kind) ? "preview" : "code";
            renderArtifacts(true);
          } else if (ev === "done") {
            state.messages[state.messages.length - 1] = data.message;
            renderMessages();
            renderStats(data.stats);
            await refreshSidebar();
          } else if (ev === "error") {
            draftAssistant.content += `\n\n> **Error:** ${data.error}`;
            renderMessages();
          }
        }
      }
    } catch (err) {
      if (err.name !== "AbortError") {
        draftAssistant.content += `\n\n> **Error:** ${err.message}`;
        renderMessages();
      }
    } finally {
      $("sendBtn").classList.remove("hidden");
      $("stopBtn").classList.add("hidden");
      state.abortCtrl = null;
    }
  }

  async function uploadFile(file) {
    if (!file) return;
    const content = await file.text();
    await api("/api/documents", {
      method: "POST",
      body: JSON.stringify({ filename: file.name, content, conversation_id: state.currentConvId }),
    });
    await refreshDocs();
    showToast(`Uploaded ${file.name} for Hybrid RAG / analysis!`);
  }

  async function init() {
    state.config = await api("/api/config");
    $("personaSelect").innerHTML = state.config.personas.map((p) => `<option value="${p.id}">${escapeHtml(p.name)}</option>`).join("");
    $("providerSelect").value = state.config.default_provider || "offline";
    populateModels();
    await refreshSidebar();
    await refreshDocs();

    // Theme manager: Obsidian Noir (default) -> Classic Dark -> Platinum Light
    const themeMeta = {
      obsidian: { label: "Obsidian Noir", icon: "✦" },
      dark: { label: "Classic Dark", icon: "◐" },
      light: { label: "Platinum Light", icon: "○" },
    };
    const themeOrder = ["obsidian", "dark", "light"];
    function applyTheme(theme) {
      const valid = themeMeta[theme] ? theme : "obsidian";
      document.documentElement.dataset.theme = valid;
      localStorage.setItem("avsai_theme", valid);
      $("themeToggle").textContent = themeMeta[valid].icon;
      const sub = document.querySelector(".brand-sub");
      if (sub) sub.textContent = themeMeta[valid].label;
      if ($("themeSelect")) $("themeSelect").value = valid;
    }
    applyTheme(localStorage.getItem("avsai_theme") || "obsidian");
    $("themeToggle").addEventListener("click", () => {
      const cur = document.documentElement.dataset.theme || "obsidian";
      const next = themeOrder[(themeOrder.indexOf(cur) + 1) % themeOrder.length];
      applyTheme(next);
      showToast(`Theme: ${themeMeta[next].label}`);
    });
    if ($("themeSelect")) {
      $("themeSelect").addEventListener("change", (e) => {
        applyTheme(e.target.value);
        showToast(`Theme: ${themeMeta[e.target.value].label}`);
      });
    }

    $("providerSelect").addEventListener("change", populateModels);
    $("newChatBtn").addEventListener("click", resetToWelcome);
    $("searchInput").addEventListener("input", refreshSidebar);
    $("folderFilter").addEventListener("change", refreshSidebar);
    $("menuBtn").addEventListener("click", () => $("sidebar").classList.toggle("open"));

    $("newFolderBtn").addEventListener("click", async () => {
      const name = prompt("New folder name:");
      if (name && name.trim()) {
        await api("/api/folders", { method: "POST", body: JSON.stringify({ name: name.trim() }) });
        await refreshSidebar();
      }
    });

    $("sendBtn").addEventListener("click", () => sendMessage($("promptInput").value));
    $("stopBtn").addEventListener("click", () => state.abortCtrl?.abort());
    $("promptInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendMessage($("promptInput").value);
      }
    });
    $("promptInput").addEventListener("input", (e) => {
      e.target.style.height = "auto";
      e.target.style.height = `${Math.min(e.target.scrollHeight, 160)}px`;
    });

    document.querySelectorAll(".starter-card").forEach((card) => {
      card.addEventListener("click", () => sendMessage(card.dataset.prompt));
    });

    $("uploadBtn").addEventListener("click", () => $("fileInput").click());
    $("modalUploadBtn").addEventListener("click", () => $("fileInput").click());
    $("fileInput").addEventListener("change", (e) => {
      uploadFile(e.target.files[0]);
      e.target.value = "";
    });

    $("exportMdBtn").addEventListener("click", () => {
      if (!state.currentConvId) return showToast("Start a chat first.");
      window.location.href = `/api/conversations/${state.currentConvId}/export?format=md`;
    });
    $("exportJsonBtn").addEventListener("click", () => {
      if (!state.currentConvId) return showToast("Start a chat first.");
      window.location.href = `/api/conversations/${state.currentConvId}/export?format=json`;
    });

    $("toggleArtifactsBtn").addEventListener("click", () => $("artifactPanel").classList.toggle("hidden"));
    $("closeArtifactBtn").addEventListener("click", () => $("artifactPanel").classList.add("hidden"));
    $("artPreviewTab").addEventListener("click", () => { state.artifactView = "preview"; renderArtifacts(); });
    $("artCodeTab").addEventListener("click", () => { state.artifactView = "code"; renderArtifacts(); });
    $("artCopyBtn").addEventListener("click", () => {
      if (state.activeArtifact) {
        navigator.clipboard.writeText(state.activeArtifact.content);
        showToast("Artifact copied.");
      }
    });
    $("artDownloadBtn").addEventListener("click", () => {
      if (!state.activeArtifact) return;
      const blob = new Blob([state.activeArtifact.content], { type: "text/plain" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `${state.activeArtifact.title.replace(/\s+/g, "_")}.${state.activeArtifact.language || "txt"}`;
      a.click();
    });

    $("settingsBtn").addEventListener("click", () => $("settingsModal").classList.remove("hidden"));
    $("docsModalBtn").addEventListener("click", async () => { await refreshDocs(); $("docsModal").classList.remove("hidden"); });
    $("tempSlider").addEventListener("input", (e) => { $("tempVal").textContent = e.target.value; });
    document.querySelectorAll("[data-close]").forEach((b) => {
      b.addEventListener("click", () => $(b.dataset.close).classList.add("hidden"));
    });
    // ---- AVSAI v2.0 Modules: Memory, Slash Prompts, Analytics ----
    let cachedPrompts = [];
    async function refreshMemories() {
      const data = await api("/api/memories");
      $("memoryList").innerHTML = data.memories.length
        ? data.memories.map((m) => `
            <div class="doc-row">
              <span><span class="cat-tag">${escapeHtml(m.category)}</span> ${escapeHtml(m.content)}</span>
              <span style="display:flex;gap:4px;">
                <button class="ghost-btn sm" data-mpin="${m.id}" data-val="${m.pinned ? 0 : 1}">${m.pinned ? "📌" : "Pin"}</button>
                <button class="ghost-btn sm" data-mdel-mem="${m.id}">×</button>
              </span>
            </div>`).join("")
        : `<div style="font-size:12.5px;color:var(--muted);">No saved memories yet. Say "Remember I prefer concise Python" in chat or add one above.</div>`;
      $("memoryList").querySelectorAll("[data-mpin]").forEach((b) => {
        b.addEventListener("click", async () => {
          await api(`/api/memories/${b.dataset.mpin}`, { method: "PATCH", body: JSON.stringify({ pinned: Number(b.dataset.val) }) });
          await refreshMemories();
        });
      });
      $("memoryList").querySelectorAll("[data-mdel-mem]").forEach((b) => {
        b.addEventListener("click", async () => {
          await api(`/api/memories/${b.dataset.mdelMem}`, { method: "DELETE" });
          await refreshMemories();
        });
      });
    }

    async function refreshPrompts() {
      const data = await api("/api/prompts");
      cachedPrompts = data.prompts || [];
      $("promptsList").innerHTML = cachedPrompts.map((p) => `
        <div class="doc-row" style="flex-direction:column;align-items:stretch;gap:6px;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span><strong>/${escapeHtml(p.slug)}</strong> · ${escapeHtml(p.title)} <span class="cat-tag">${escapeHtml(p.category)}</span></span>
            <span style="display:flex;gap:5px;">
              <button class="ghost-btn sm" data-use-prm="${p.slug}">Use</button>
              ${p.is_builtin ? "" : `<button class="ghost-btn sm" data-del-prm="${p.id}">×</button>`}
            </span>
          </div>
          <div style="font-size:11.5px;color:var(--muted);">${escapeHtml(p.template)}</div>
        </div>`).join("");
      $("promptsList").querySelectorAll("[data-use-prm]").forEach((b) => {
        b.addEventListener("click", () => {
          const prm = cachedPrompts.find((x) => x.slug === b.dataset.usePrm);
          if (prm) {
            $("promptInput").value = prm.template;
            $("promptsModal").classList.add("hidden");
            $("promptInput").focus();
          }
        });
      });
      $("promptsList").querySelectorAll("[data-del-prm]").forEach((b) => {
        b.addEventListener("click", async () => {
          await api(`/api/prompts/${b.dataset.delPrm}`, { method: "DELETE" });
          await refreshPrompts();
        });
      });
    }

    async function refreshAnalytics() {
      const d = await api("/api/analytics");
      const s = d.stats;
      const grades = Object.entries(d.quality_grades || {}).map(([g, n]) => `${g}: ${n}`).join(" · ") || "No evals yet";
      const toolRows = (d.tool_breakdown || []).map((t) => `<tr><td><code>${escapeHtml(t.tool_name)}</code></td><td>${t.runs}</td><td>${t.ok_count}/${t.runs}</td><td>${t.avg_ms} ms</td></tr>`).join("");
      const provRows = (d.provider_breakdown || []).map((p) => `<tr><td><code>${escapeHtml(p.provider)}</code></td><td>${p.replies}</td><td>${p.avg_latency_ms} ms</td><td>${p.tokens}</td><td>$${Number(p.cost_usd).toFixed(5)}</td></tr>`).join("");
      $("analyticsBody").innerHTML = `
        <div class="kpi-grid">
          <div class="kpi-card"><div class="kpi-val">${Math.round((s.avg_quality_score || 0) * 100)}%</div><div class="kpi-lbl">Avg Quality Score</div></div>
          <div class="kpi-card"><div class="kpi-val">${s.tool_runs || 0}</div><div class="kpi-lbl">Agent Tool Runs</div></div>
          <div class="kpi-card"><div class="kpi-val">${s.memories || 0}</div><div class="kpi-lbl">Saved Memories</div></div>
          <div class="kpi-card"><div class="kpi-val">${s.feedback_up || 0}/${(s.feedback_up || 0) + (s.feedback_down || 0)}</div><div class="kpi-lbl">Positive Feedback</div></div>
        </div>
        <div class="section-sub">Quality Grades: ${escapeHtml(grades)}</div>
        <div class="section-sub">Agent Tool Usage</div>
        <table class="mini-table"><thead><tr><th>Tool</th><th>Runs</th><th>OK</th><th>Avg Latency</th></tr></thead><tbody>${toolRows || '<tr><td colspan="4" style="color:var(--muted)">No tool runs yet.</td></tr>'}</tbody></table>
        <div class="section-sub">Provider Telemetry</div>
        <table class="mini-table"><thead><tr><th>Provider</th><th>Replies</th><th>Avg Latency</th><th>Tokens</th><th>Cost</th></tr></thead><tbody>${provRows || '<tr><td colspan="5" style="color:var(--muted)">No replies yet.</td></tr>'}</tbody></table>
      `;
    }

    // Slash '/' prompt autocomplete
    $("promptInput").addEventListener("input", () => {
      const val = $("promptInput").value;
      const popup = $("slashPopup");
      if (val.startsWith("/") && !val.includes(" ") && cachedPrompts.length) {
        const q = val.slice(1).toLowerCase();
        const matches = cachedPrompts.filter((p) => p.slug.includes(q) || p.title.toLowerCase().includes(q));
        if (matches.length) {
          popup.innerHTML = matches.map((p) => `<button class="slash-item" data-sp="${p.slug}"><strong>${escapeHtml(p.title)}</strong><span>/${escapeHtml(p.slug)}</span></button>`).join("");
          popup.classList.remove("hidden");
          popup.querySelectorAll("[data-sp]").forEach((b) => {
            b.addEventListener("click", () => {
              const prm = cachedPrompts.find((x) => x.slug === b.dataset.sp);
              if (prm) $("promptInput").value = prm.template;
              popup.classList.add("hidden");
              $("promptInput").focus();
            });
          });
          return;
        }
      }
      popup.classList.add("hidden");
    });

    $("memoryModalBtn").addEventListener("click", async () => { await refreshMemories(); $("memoryModal").classList.remove("hidden"); });
    $("addMemBtn").addEventListener("click", async () => {
      const content = $("newMemInput").value.trim();
      if (!content) return;
      await api("/api/memories", { method: "POST", body: JSON.stringify({ content, category: $("newMemCat").value, pinned: true }) });
      $("newMemInput").value = "";
      await refreshMemories();
      showToast("Memory saved.");
    });
    $("promptsModalBtn").addEventListener("click", async () => { await refreshPrompts(); $("promptsModal").classList.remove("hidden"); });
    $("addPrmBtn").addEventListener("click", async () => {
      const title = $("newPrmTitle").value.trim();
      const template = $("newPrmBody").value.trim();
      if (!title || !template) return showToast("Title and template required.");
      await api("/api/prompts", { method: "POST", body: JSON.stringify({ title, category: $("newPrmCat").value || "Custom", template }) });
      $("newPrmTitle").value = ""; $("newPrmCat").value = ""; $("newPrmBody").value = "";
      await refreshPrompts();
      showToast("Prompt template saved.");
    });
    $("analyticsModalBtn").addEventListener("click", async () => { await refreshAnalytics(); $("analyticsModal").classList.remove("hidden"); });
    $("refreshAnalyticsBtn").addEventListener("click", refreshAnalytics);

    refreshPrompts();

    $("saveSettingsBtn").addEventListener("click", async () => {
      await api("/api/settings/keys", {
        method: "POST",
        body: JSON.stringify({
          openai_api_key: $("keyOpenAI").value,
          anthropic_api_key: $("keyAnthropic").value,
          gemini_api_key: $("keyGemini").value,
          ollama_base_url: $("urlOllama").value,
        }),
      });
      $("settingsModal").classList.add("hidden");
      showToast("Session API keys updated.");
    });
  }

  init();
})();
