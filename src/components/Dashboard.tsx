import { useEffect, useMemo, useState } from "react";
import { invoke } from "@tauri-apps/api/core";

const session = invoke<[number, string]>("sidecar_session");
async function localFetch(path: string, options: RequestInit = {}) {
  const [port, token] = await session;
  const headers = new Headers(options.headers);
  headers.set("Authorization", "Bearer " + token);
  const res = await fetch("http://127.0.0.1:" + port + path, {
    ...options, headers, redirect: "error", cache: "no-store",
  });
  if (!res.ok) throw new Error("LocalFlow service error " + res.status);
  return res;
}
const APP_VERSION = "2.0.3";
// Set your GitHub repo slug ("username/localflow") to enable automatic update notifications
const GITHUB_REPO = "santosh949/localflow";

type Section = "studio" | "analytics" | "history" | "dictionary" | "general" | "about";
type Theme = "dark" | "light";
type AppProfile = "default" | "code" | "chat" | "email";

interface AnalyticsData {
  total_dictations: number;
  total_words: number;
  avg_wpm: number;
  peak_hour: number | null;
  heatmap: { date: string; words: number }[];
  top_words: { word: string; count: number }[];
  app_breakdown: { profile: string; words: number }[];
  formatter_split: { engine: string; count: number }[];
  intent_breakdown: { intent: string; count: number }[];
}

interface HistoryItem {
  id: number;
  created_at: string;
  app_name: string;
  app_profile: string;
  raw_text: string;
  formatted_text: string;
  latency_ms: number;
  formatter_used: string;
}

interface DictItem {
  id: number;
  spoken_form: string;
  written_form: string;
  app_profile?: string;
}

interface CandidateItem {
  id: number;
  spoken_form: string;
  written_form: string;
  app_profile: string;
  hit_count: number;
}

interface SnippetItem {
  id: number;
  trigger_phrase: string;
  expansion_text: string;
}

const StudioIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <rect width="7" height="9" x="3" y="3" rx="1" />
    <rect width="7" height="5" x="14" y="3" rx="1" />
    <rect width="7" height="9" x="14" y="12" rx="1" />
    <rect width="7" height="5" x="3" y="16" rx="1" />
  </svg>
);

const MicIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z" />
    <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
    <line x1="12" x2="12" y1="19" y2="22" />
  </svg>
);

const ChartIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M3 3v18h18" />
    <path d="m19 9-5 5-4-4-3 3" />
  </svg>
);

const HistoryIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
    <path d="M3 3v5h5" />
    <path d="M12 7v5l4 2" />
  </svg>
);

const BookIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20" />
  </svg>
);

const SlidersIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <line x1="4" x2="4" y1="21" y2="14" />
    <line x1="4" x2="4" y1="10" y2="3" />
    <line x1="12" x2="12" y1="21" y2="12" />
    <line x1="12" x2="12" y1="8" y2="3" />
    <line x1="20" x2="20" y1="21" y2="16" />
    <line x1="20" x2="20" y1="12" y2="3" />
    <line x1="2" x2="6" y1="14" y2="14" />
    <line x1="10" x2="14" y1="8" y2="8" />
    <line x1="18" x2="22" y1="16" y2="16" />
  </svg>
);

const InfoIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <circle cx="12" cy="12" r="10" />
    <path d="M12 16v-4" />
    <path d="M12 8h.01" />
  </svg>
);

const CopyIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <rect width="14" height="14" x="8" y="8" rx="2" ry="2" />
    <path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" />
  </svg>
);

const CheckIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
    <polyline points="20 6 9 17 4 12" />
  </svg>
);

const TrashIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M3 6h18" />
    <path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6" />
    <path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2" />
  </svg>
);

function formatRelative(iso: string): string {
  const diffSec = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (diffSec < 60) return "just now";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return new Date(iso).toLocaleDateString();
}

export function Dashboard() {
  const [section, setSection] = useState<Section>("studio");
  const [theme, setTheme] = useState<Theme>(() => {
    const saved = localStorage.getItem("localflow-theme");
    return saved === "light" ? "light" : "dark";
  });
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [query, setQuery] = useState("");
  const [profileFilter, setProfileFilter] = useState<"all" | AppProfile>("all");
  const [showRaw, setShowRaw] = useState(false);
  const [copiedId, setCopiedId] = useState<number | null>(null);
  const [dict, setDict] = useState<DictItem[]>([]);
  const [candidates, setCandidates] = useState<CandidateItem[]>([]);
  const [spoken, setSpoken] = useState("");
  const [written, setWritten] = useState("");
  const [dictProfile, setDictProfile] = useState<"all" | AppProfile>("all");
  const [editingHistoryId, setEditingHistoryId] = useState<number | null>(null);
  const [editingHistoryText, setEditingHistoryText] = useState("");
  const [snippets, setSnippets] = useState<SnippetItem[]>([]);
  const [trigger, setTrigger] = useState("");
  const [expansion, setExpansion] = useState("");
  const [privateMode, setPrivateMode] = useState(() => localStorage.getItem("lf-private") === "1");
  const [rawMode, setRawMode] = useState(() => localStorage.getItem("lf-raw") === "1");
  const [preferLocal, setPreferLocal] = useState(() => localStorage.getItem("lf-local") === "1");
  const [muteWhileRec, setMuteWhileRec] = useState(() => localStorage.getItem("lf-mute") === "1");
  const [audioChime, setAudioChime] = useState(() => localStorage.getItem("lf-chime") !== "0");
  const [autostart, setAutostart] = useState(false);
  const [hotkeyVk, setHotkeyVk] = useState<number>(() => Number(localStorage.getItem("lf-hotkey")) || 165);
  const [groqKey1, setGroqKey1] = useState("");
  const [groqKey2, setGroqKey2] = useState("");
  const [key1Mask, setKey1Mask] = useState("");
  const [key2Mask, setKey2Mask] = useState("");
  const [keysSaved, setKeysSaved] = useState(false);
  const [updateInfo, setUpdateInfo] = useState<{ tag: string; url: string } | null>(null);
  const [health, setHealth] = useState<Record<string, unknown> | null>(null);
  const [analytics, setAnalytics] = useState<AnalyticsData | null>(null);

  // Live Tone Simulator state
  const [simInput, setSimInput] = useState(
    "um hey can you check if the groq api is up actually first pull main second run tests"
  );
  const [simProfile, setSimProfile] = useState<AppProfile>("default");
  const [simOutput, setSimOutput] = useState("");
  const [simMeta, setSimMeta] = useState("");
  const [simBusy, setSimBusy] = useState(false);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("localflow-theme", theme);
  }, [theme]);

  const loadData = async () => {
    try {
      const [h, d, c, s, hl, an, cfg] = await Promise.all([
        localFetch(`/history?limit=60&q=${encodeURIComponent(query)}`).then((r) => r.json()),
        localFetch(`/dictionary`).then((r) => r.json()),
        localFetch(`/learning/candidates`).then((r) => r.json()),
        localFetch(`/snippets`).then((r) => r.json()),
        localFetch(`/health`).then((r) => r.json()),
        localFetch(`/analytics`).then((r) => r.json()),
        localFetch(`/config`).then((r) => r.json()),
      ]);
      setHistory(h.items || []);
      setDict(d.items || []);
      setCandidates(c.items || []);
      setSnippets(s.items || []);
      setHealth(hl);
      setAnalytics(an);
      setKey1Mask(cfg.key_1_masked || "");
      setKey2Mask(cfg.key_2_masked || "");
    } catch {
      setHealth(null);
    }
  };

  useEffect(() => {
    if (!GITHUB_REPO) return;
    fetch(`https://api.github.com/repos/${GITHUB_REPO}/releases/latest`)
      .then((r) => (r.ok ? r.json() : null))
      .then((rel) => {
        const tag = String(rel?.tag_name || "").replace(/^v/, "");
        if (/^\d+\.\d+\.\d+$/.test(tag) && tag.localeCompare(APP_VERSION, "en", { numeric: true }) > 0 && rel?.html_url) {
          setUpdateInfo({ tag: `v${tag}`, url: String(rel.html_url) });
        }
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    invoke<boolean>("get_autostart").then(setAutostart).catch(() => {});
    invoke("update_settings", {
      rawMode,
      privateMode,
      preferLocal,
      muteWhileRecording: muteWhileRec,
      audioChime,
    }).catch(() => {});
    invoke("set_hotkey", { vk: hotkeyVk }).catch(() => {});
  }, []);

  useEffect(() => {
    loadData();
    const timer = setInterval(loadData, 4000);
    return () => clearInterval(timer);
  }, [query]);

  const copyText = async (id: number, text: string) => {
    await navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 1400);
  };

  const runSimulator = async () => {
    if (!simInput.trim() || simBusy) return;
    setSimBusy(true);
    try {
      const res = await localFetch(`/format`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: simInput,
          app_profile: simProfile,
          raw_mode: rawMode,
          prefer_local: privateMode || preferLocal,
        }),
      }).then((r) => r.json());
      setSimOutput(res.formatted_text || "");
      setSimMeta(`${res.latency_ms} ms • ${res.formatter_used}`);
    } catch {
      setSimOutput("Sidecar offline.");
      setSimMeta("");
    } finally {
      setSimBusy(false);
    }
  };

  const addDict = async () => {
    if (!spoken.trim() || !written.trim()) return;
    await localFetch(`/dictionary`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ spoken_form: spoken, written_form: written, app_profile: dictProfile }),
    });
    setSpoken("");
    setWritten("");
    loadData();
  };

  const saveHistoryCorrection = async (id: number) => {
    if (!editingHistoryText.trim()) return;
    await localFetch(`/history/${id}/correct`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ edited_text: editingHistoryText }),
    });
    setEditingHistoryId(null);
    setEditingHistoryText("");
    loadData();
  };

  const hotkeyLabel = hotkeyVk === 163 ? "Right Ctrl" : hotkeyVk === 120 ? "F9" : "Right Alt";
  const sttLabel = health?.stt_provider ? String(health.stt_provider) : "Offline";
  const isCuda = sttLabel.includes("cuda");

  const addSnippet = async () => {
    if (!trigger.trim() || !expansion.trim()) return;
    await localFetch(`/snippets`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ trigger_phrase: trigger, expansion_text: expansion }),
    });
    setTrigger("");
    setExpansion("");
    loadData();
  };

  const syncSettings = async (
    nextRaw: boolean,
    nextLocal: boolean,
    nextMute = muteWhileRec,
    nextChime = audioChime,
    nextPrivate = privateMode
  ) => {
    setRawMode(nextRaw);
    setPreferLocal(nextLocal);
    setMuteWhileRec(nextMute);
    setAudioChime(nextChime);
    localStorage.setItem("lf-raw", nextRaw ? "1" : "0");
    localStorage.setItem("lf-local", nextLocal ? "1" : "0");
    localStorage.setItem("lf-mute", nextMute ? "1" : "0");
    localStorage.setItem("lf-chime", nextChime ? "1" : "0");
    try {
      await invoke("update_settings", {
        privateMode: nextPrivate,
        rawMode: nextRaw,
        preferLocal: nextLocal,
        muteWhileRecording: nextMute,
        audioChime: nextChime,
      });
      setPrivateMode(nextPrivate);
      localStorage.setItem("lf-private", nextPrivate ? "1" : "0");
    } catch {
      window.alert("Could not apply dictation settings. Restart LocalFlow before dictating.");
    }
  };

  const saveGroqKeys = async () => {
    await localFetch(`/config`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ groq_api_key: groqKey1, groq_api_key_2: groqKey2 }),
    });
    setGroqKey1("");
    setGroqKey2("");
    setKeysSaved(true);
    setTimeout(() => setKeysSaved(false), 1800);
    loadData();
  };

  const toggleAutostart = async () => {
    const next = !autostart;
    setAutostart(next);
    try {
      await invoke("set_autostart", { enabled: next });
    } catch {
      // ignore in browser preview
    }
  };

  const changeHotkey = async (vk: number) => {
    setHotkeyVk(vk);
    localStorage.setItem("lf-hotkey", String(vk));
    try {
      await invoke("set_hotkey", { vk });
    } catch {
      // ignore in browser preview
    }
  };

  const stats = useMemo(() => {
    const totalWords = history.reduce(
      (acc, h) => acc + h.formatted_text.trim().split(/\s+/).filter(Boolean).length,
      0
    );
    // ~40 WPM typing vs ~140 WPM speaking -> ~1.07s saved per word
    const minsSaved = Math.max(0, Math.round((totalWords * 1.07) / 60));
    const recent = history.slice(0, 8).reverse();
    const avgMs =
      recent.length > 0
        ? Math.round(recent.reduce((a, b) => a + b.latency_ms, 0) / recent.length)
        : 0;
    const maxMs = Math.max(1200, ...recent.map((r) => r.latency_ms));
    return { totalWords, minsSaved, recent, avgMs, maxMs };
  }, [history]);

  const filteredHistory = useMemo(
    () =>
      profileFilter === "all"
        ? history
        : history.filter((h) => h.app_profile === profileFilter),
    [history, profileFilter]
  );

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div>
          <div className="brand">
            <div className="brand-mark">
              <MicIcon />
            </div>
            <span className="brand-name">LocalFlow</span>
          </div>

          <nav className="nav-list" aria-label="Primary Navigation">
            <button className={`nav-item ${section === "studio" ? "active" : ""}`} onClick={() => setSection("studio")}>
              <StudioIcon /> Studio
            </button>
            <button className={`nav-item ${section === "analytics" ? "active" : ""}`} onClick={() => setSection("analytics")}>
              <ChartIcon /> Analytics
            </button>
            <button className={`nav-item ${section === "history" ? "active" : ""}`} onClick={() => setSection("history")}>
              <HistoryIcon /> History
            </button>
            <button className={`nav-item ${section === "dictionary" ? "active" : ""}`} onClick={() => setSection("dictionary")}>
              <BookIcon /> Vocabulary
            </button>
            <button className={`nav-item ${section === "general" ? "active" : ""}`} onClick={() => setSection("general")}>
              <SlidersIcon /> Settings
            </button>
            <button className={`nav-item ${section === "about" ? "active" : ""}`} onClick={() => setSection("about")}>
              <InfoIcon /> About
            </button>
          </nav>
        </div>

        <div className="sidebar-footer">
          {updateInfo && (
            <a
              href={updateInfo.url}
              target="_blank"
              rel="noreferrer"
              className="status-chip"
              style={{ borderColor: "var(--accent)", color: "var(--accent-ink)", textDecoration: "none" }}
            >
              Update {updateInfo.tag} →
            </a>
          )}
          <div className="status-chip">
            <span className={`status-dot ${health ? (health.stt_loaded ? "ok" : "warn") : "off"}`} />
            <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {health
                ? health.stt_loaded
                  ? String(health.stt_provider)
                  : "Warming AI Engine..."
                : "Sidecar Offline"}
            </span>
          </div>
        </div>
      </aside>

      <main className="main-area">
        {section === "studio" && (
          <div>
            <div className="page-header">
              <div>
                <h1 className="page-title">Voice Studio</h1>
                <p className="page-sub">Hold {hotkeyLabel} anywhere to dictate • Double-tap for hands-free</p>
              </div>
              <span className="kbd">{hotkeyLabel}</span>
            </div>

            <div className="bento-grid">
              <div className="bento-card">
                <span className="bento-label">Words Dictated</span>
                <div className="bento-val">{stats.totalWords.toLocaleString()}</div>
                <span className="bento-sub">~{stats.minsSaved} min saved vs typing</span>
              </div>

              <div className="bento-card">
                <span className="bento-label">Recent Speed</span>
                <div className="bento-val">{stats.avgMs > 0 ? `${stats.avgMs} ms` : "—"}</div>
                <div className="sparkline" aria-hidden="true">
                  {stats.recent.length > 0
                    ? stats.recent.map((r) => (
                        <div
                          key={r.id}
                          className="spark-bar"
                          title={`${r.latency_ms} ms`}
                          style={{ height: `${Math.max(16, Math.round((r.latency_ms / stats.maxMs) * 100))}%` }}
                        />
                      ))
                    : [30, 50, 40, 60, 45].map((h, i) => (
                        <div key={i} className="spark-bar" style={{ height: `${h}%`, opacity: 0.3 }} />
                      ))}
                </div>
              </div>

              <div className="bento-card">
                <span className="bento-label">Active Pipeline</span>
                <div className="bento-val" style={{ fontSize: 16 }}>
                  {health ? (health.stt_loaded ? (isCuda ? "CUDA active" : "CPU Fallback") : "Loading speech model…") : "Offline"}
                </div>
                <span className="bento-sub">
                  {sttLabel} • {privateMode ? "Private dictation" : rawMode ? "Raw" : preferLocal || !health?.groq_configured ? "Local formatting" : "Groq with local fallback"}
                </span>
              </div>
            </div>

            <div className="group-label">Live Tone & List Sandbox</div>
            <div className="group-card" style={{ padding: 16 }}>
              <div className="filter-row">
                {(["default", "code", "chat", "email"] as AppProfile[]).map((p) => (
                  <button
                    key={p}
                    className={`filter-pill ${simProfile === p ? "active" : ""}`}
                    onClick={() => setSimProfile(p)}
                  >
                    {p.charAt(0).toUpperCase() + p.slice(1)} Tone
                  </button>
                ))}
              </div>
              <textarea
                className="textarea"
                rows={2}
                style={{ width: "100%", resize: "vertical", marginBottom: 10 }}
                value={simInput}
                onChange={(e) => setSimInput(e.target.value)}
                placeholder="Type or paste raw speech text to preview tone + list formatting..."
              />
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
                <span style={{ fontSize: 12, color: "var(--ink-3)" }}>{simMeta}</span>
                <button className="btn btn-primary" onClick={runSimulator} disabled={simBusy}>
                  {simBusy ? "Formatting..." : "Test Format"}
                </button>
              </div>
              {simOutput && (
                <div
                  style={{
                    marginTop: 12,
                    padding: 12,
                    borderRadius: 8,
                    background: "var(--bg)",
                    border: "1px solid var(--line)",
                    whiteSpace: "pre-wrap",
                    fontSize: 13.5,
                  }}
                >
                  {simOutput}
                </div>
              )}
            </div>

            {history[0] && (
              <>
                <div className="group-label">Latest Dictation</div>
                <div className="group-card">
                  <div className="history-row">
                    <div className="history-meta">
                      <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                        <span className="chip">{history[0].app_name}</span>
                        <span className="chip fast">{history[0].latency_ms} ms</span>
                        <span>{formatRelative(history[0].created_at)}</span>
                      </div>
                      <button
                        className="icon-btn"
                        aria-label="Copy latest dictation"
                        onClick={() => copyText(history[0].id, history[0].formatted_text)}
                      >
                        {copiedId === history[0].id ? <CheckIcon /> : <CopyIcon />}
                      </button>
                    </div>
                    <div className="history-text">{history[0].formatted_text}</div>
                  </div>
                </div>
              </>
            )}
          </div>
        )}

        {section === "analytics" && (
          <div>
            <div className="page-header">
              <div>
                <h1 className="page-title">Analytics</h1>
                <p className="page-sub">Talking speed, daily activity heatmap, and top vocabulary</p>
              </div>
            </div>

            <div className="bento-grid">
              <div className="bento-card">
                <span className="bento-label">Talking Speed</span>
                <div className="bento-val">
                  {analytics && analytics.avg_wpm > 0 ? `${analytics.avg_wpm} WPM` : "—"}
                </div>
                <span className="bento-sub">vs ~40 WPM average typing</span>
              </div>
              <div className="bento-card">
                <span className="bento-label">Total Spoken</span>
                <div className="bento-val">{(analytics?.total_words ?? 0).toLocaleString()}</div>
                <span className="bento-sub">{analytics?.total_dictations ?? 0} dictations</span>
              </div>
              <div className="bento-card">
                <span className="bento-label">Peak Hour</span>
                <div className="bento-val">
                  {analytics?.peak_hour !== null && analytics?.peak_hour !== undefined
                    ? `${analytics.peak_hour % 12 || 12} ${analytics.peak_hour >= 12 ? "PM" : "AM"}`
                    : "—"}
                </div>
                <span className="bento-sub">Most active dictation time</span>
              </div>
            </div>

            <div className="group-label">Daily Word Activity (Last 16 Weeks)</div>
            <div className="group-card heatmap-wrap">
              <div className="heatmap-grid">
                {(analytics?.heatmap ?? []).map((cell) => {
                  const lvl =
                    cell.words === 0
                      ? ""
                      : cell.words <= 50
                      ? "l1"
                      : cell.words <= 150
                      ? "l2"
                      : cell.words <= 400
                      ? "l3"
                      : "l4";
                  return (
                    <div
                      key={cell.date}
                      className={`hm-cell ${lvl}`}
                      title={`${cell.date}: ${cell.words} words`}
                    />
                  );
                })}
              </div>
              <div className="heatmap-legend">
                <span>Less</span>
                <span className="hm-cell" />
                <span className="hm-cell l1" />
                <span className="hm-cell l2" />
                <span className="hm-cell l3" />
                <span className="hm-cell l4" />
                <span>More</span>
              </div>
            </div>

            <div className="analytics-cols">
              <div>
                <div className="group-label">Most Frequent Words</div>
                <div className="group-card">
                  {(analytics?.top_words ?? []).slice(0, 8).map((tw) => {
                    const maxC = analytics?.top_words[0]?.count || 1;
                    return (
                      <div key={tw.word} className="freq-row">
                        <span className="freq-word">{tw.word}</span>
                        <div className="freq-track">
                          <div
                            className="freq-fill"
                            style={{ width: `${Math.round((tw.count / maxC) * 100)}%` }}
                          />
                        </div>
                        <span className="freq-count">{tw.count}</span>
                      </div>
                    );
                  })}
                  {(analytics?.top_words ?? []).length === 0 && (
                    <div className="setting-row">
                      <div className="setting-info">
                        <p>Speak a few sentences to populate word stats.</p>
                      </div>
                    </div>
                  )}
                </div>
              </div>

              <div>
                <div className="group-label">Voice Typing Mix</div>
                <div className="group-card">
                  {(analytics?.intent_breakdown ?? []).map((ib) => (
                    <div key={ib.intent} className="setting-row">
                      <div className="setting-info">
                        <h4>{ib.intent}</h4>
                      </div>
                      <span className="chip fast">{ib.count}×</span>
                    </div>
                  ))}
                  {(analytics?.intent_breakdown ?? []).length === 0 && (
                    <div className="setting-row">
                      <div className="setting-info">
                        <p>No dictations recorded yet.</p>
                      </div>
                    </div>
                  )}
                </div>

                <div className="group-label">Leaderboard (Verified Local Stats)</div>
                <div className="group-card">
                  <div className="setting-row">
                    <div className="setting-info">
                      <h4>#1 You (This PC)</h4>
                      <p>
                        {analytics?.total_dictations
                          ? `Avg ${Math.round((analytics.total_words || 0) / analytics.total_dictations)} words/dictation • Local-only (add remote sync API for global multi-device)`
                          : "No dictations yet"}
                      </p>
                    </div>
                    <span className="chip fast">
                      {analytics && analytics.avg_wpm > 0 ? `${analytics.avg_wpm} WPM` : "—"}
                    </span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}

        {section === "history" && (
          <div>
            <div className="page-header">
              <div>
                <h1 className="page-title">History</h1>
                <p className="page-sub">{filteredHistory.length} dictations</p>
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                <button className="btn" onClick={() => setShowRaw((v) => !v)}>
                  {showRaw ? "Hide Raw" : "Show Raw"}
                </button>
                <button className="btn" onClick={loadData}>
                  Refresh
                </button>
              </div>
            </div>

            <div style={{ marginBottom: 10 }}>
              <input
                className="input"
                style={{ width: "100%" }}
                placeholder="Search transcriptions or apps..."
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>

            <div className="filter-row">
              {(["all", "default", "code", "chat", "email"] as const).map((p) => (
                <button
                  key={p}
                  className={`filter-pill ${profileFilter === p ? "active" : ""}`}
                  onClick={() => setProfileFilter(p)}
                >
                  {p === "all" ? "All Apps" : p.charAt(0).toUpperCase() + p.slice(1)}
                </button>
              ))}
            </div>

            <div className="group-card">
              {filteredHistory.map((item) => (
                <div key={item.id} className="history-row">
                  <div className="history-meta">
                    <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                      <span className="chip">{item.app_name}</span>
                      <span className="chip">{item.app_profile}</span>
                      <span className="chip fast">{item.latency_ms} ms</span>
                      <span>{formatRelative(item.created_at)}</span>
                    </div>
                    <div style={{ display: "flex", gap: 6 }}>
                      <button
                        className="btn"
                        style={{ padding: "4px 10px", fontSize: 12 }}
                        onClick={() => {
                          if (editingHistoryId === item.id) {
                            setEditingHistoryId(null);
                          } else {
                            setEditingHistoryId(item.id);
                            setEditingHistoryText(item.formatted_text);
                          }
                        }}
                      >
                        {editingHistoryId === item.id ? "Cancel" : "Fix & Teach"}
                      </button>
                      <button
                        className="icon-btn"
                        aria-label="Copy formatted text"
                        onClick={() => copyText(item.id, item.formatted_text)}
                      >
                        {copiedId === item.id ? <CheckIcon /> : <CopyIcon />}
                      </button>
                    </div>
                  </div>
                  {editingHistoryId === item.id ? (
                    <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
                      <input
                        className="input"
                        style={{ flex: 1 }}
                        value={editingHistoryText}
                        onChange={(e) => setEditingHistoryText(e.target.value)}
                      />
                      <button className="btn btn-primary" onClick={() => saveHistoryCorrection(item.id)}>
                        Save & Teach
                      </button>
                    </div>
                  ) : (
                    <div className="history-text">{item.formatted_text}</div>
                  )}
                  {showRaw && <div className="history-raw">Raw: {item.raw_text}</div>}
                </div>
              ))}
              {filteredHistory.length === 0 && (
                <div className="setting-row">
                  <div className="setting-info">
                    <h4>No matching dictations</h4>
                    <p>Hold {hotkeyLabel} anywhere, speak, and release to paste at your cursor.</p>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {section === "dictionary" && (
          <div>
            <div className="page-header">
              <div>
                <h1 className="page-title">Vocabulary</h1>
                <p className="page-sub">Bias Whisper toward your jargon and expand voice shortcuts</p>
              </div>
            </div>

            <div className="group-label">Custom Dictionary</div>
            <div className="group-card">
              <div className="setting-row">
                <div style={{ display: "flex", gap: 8, width: "100%" }}>
                  <input
                    className="input"
                    style={{ flex: 1 }}
                    placeholder="Spoken (e.g. crop appear)"
                    value={spoken}
                    onChange={(e) => setSpoken(e.target.value)}
                  />
                  <input
                    className="input"
                    style={{ flex: 1 }}
                    placeholder="Written (e.g. Groq API)"
                    value={written}
                    onChange={(e) => setWritten(e.target.value)}
                  />
                  <select
                    className="input"
                    style={{ width: 110 }}
                    value={dictProfile}
                    onChange={(e) => setDictProfile(e.target.value as "all" | AppProfile)}
                    aria-label="Dictionary app profile"
                  >
                    <option value="all">All Apps</option>
                    <option value="code">Code</option>
                    <option value="chat">Chat</option>
                    <option value="email">Email</option>
                  </select>
                  <button className="btn btn-primary" onClick={addDict}>
                    Add
                  </button>
                </div>
              </div>
              {dict.map((d) => (
                <div key={d.id} className="setting-row">
                  <div className="setting-info">
                    <h4>
                      {d.spoken_form} → <span style={{ color: "var(--accent-ink)" }}>{d.written_form}</span>
                      {d.app_profile && d.app_profile !== "all" && (
                        <span className="chip" style={{ marginLeft: 8 }}>{d.app_profile}</span>
                      )}
                    </h4>
                  </div>
                  <button
                    className="icon-btn"
                    aria-label={`Delete ${d.spoken_form}`}
                    onClick={async () => {
                      await localFetch(`/dictionary/${d.id}`, { method: "DELETE" });
                      loadData();
                    }}
                  >
                    <TrashIcon />
                  </button>
                </div>
              ))}
              {dict.length === 0 && (
                <div className="setting-row">
                  <div className="setting-info">
                    <p style={{ color: "var(--muted)", margin: 0 }}>
                      No custom rules yet. Add a spoken → written pair above (e.g. "trust" → "Rust").
                    </p>
                  </div>
                </div>
              )}
            </div>

            {candidates.length > 0 && (
              <>
                <div className="group-label">Auto-Learning in Progress (Promotes at 3 Edits)</div>
                <div className="group-card">
                  {candidates.map((c) => (
                    <div key={c.id} className="setting-row">
                      <div className="setting-info">
                        <h4>
                          {c.spoken_form} → <span style={{ color: "var(--accent-ink)" }}>{c.written_form}</span>
                        </h4>
                        <p>{c.hit_count}/3 edits • {c.app_profile}</p>
                      </div>
                      <div style={{ display: "flex", gap: 6 }}>
                        <button
                          className="btn btn-primary"
                          style={{ padding: "5px 10px", fontSize: 12 }}
                          onClick={async () => {
                            await localFetch(`/learning/candidates/${c.id}/promote`, { method: "POST" });
                            loadData();
                          }}
                        >
                          Promote
                        </button>
                        <button
                          className="icon-btn"
                          aria-label={`Dismiss ${c.spoken_form}`}
                          onClick={async () => {
                            await localFetch(`/learning/candidates/${c.id}`, { method: "DELETE" });
                            loadData();
                          }}
                        >
                          <TrashIcon />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </>
            )}

            {analytics && analytics.top_words.length > 0 && (
              <>
                <div className="group-label">Frequently Dictated Words (Click to Add)</div>
                <div className="group-card">
                  <div className="setting-row" style={{ flexWrap: "wrap", gap: 8 }}>
                    {analytics.top_words.slice(0, 18).map((w) => (
                      <button
                        key={w.word}
                        className="btn"
                        style={{ padding: "6px 12px", fontSize: 12 }}
                        onClick={() => {
                          setSpoken(w.word);
                          setWritten(w.word);
                        }}
                      >
                        {w.word} ({w.count})
                      </button>
                    ))}
                  </div>
                </div>
              </>
            )}

            <div className="group-label">Voice Snippets</div>
            <div className="group-card">
              <div className="setting-row">
                <div style={{ display: "flex", gap: 8, width: "100%" }}>
                  <input
                    className="input"
                    style={{ width: 180 }}
                    placeholder="Trigger (e.g. my email)"
                    value={trigger}
                    onChange={(e) => setTrigger(e.target.value)}
                  />
                  <input
                    className="input"
                    style={{ flex: 1 }}
                    placeholder="Full expansion text"
                    value={expansion}
                    onChange={(e) => setExpansion(e.target.value)}
                  />
                  <button className="btn btn-primary" onClick={addSnippet}>
                    Add
                  </button>
                </div>
              </div>
              {snippets.map((s) => (
                <div key={s.id} className="setting-row">
                  <div className="setting-info">
                    <h4>"{s.trigger_phrase}"</h4>
                    <p>{s.expansion_text}</p>
                  </div>
                  <button
                    className="icon-btn"
                    aria-label={`Delete ${s.trigger_phrase}`}
                    onClick={async () => {
                      await localFetch(`/snippets/${s.id}`, { method: "DELETE" });
                      loadData();
                    }}
                  >
                    <TrashIcon />
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        {section === "general" && (
          <div>
            <div className="page-header">
              <div>
                <h1 className="page-title">Settings</h1>
                <p className="page-sub">Hotkeys, formatting engine, and appearance</p>
              </div>
            </div>

            <div className="group-label">Dictation Controls</div>
            <div className="group-card">
              <div className="setting-row">
                <div className="setting-info">
                  <h4>Push-to-Talk Key</h4>
                  <p>Hold to speak, release to paste • Double-tap for hands-free</p>
                </div>
                <div className="segmented">
                  <button
                    className={`seg-btn ${hotkeyVk === 165 ? "active" : ""}`}
                    onClick={() => changeHotkey(165)}
                  >
                    Right Alt
                  </button>
                  <button
                    className={`seg-btn ${hotkeyVk === 163 ? "active" : ""}`}
                    onClick={() => changeHotkey(163)}
                  >
                    Right Ctrl
                  </button>
                  <button
                    className={`seg-btn ${hotkeyVk === 120 ? "active" : ""}`}
                    onClick={() => changeHotkey(120)}
                  >
                    F9
                  </button>
                </div>
              </div>
              <div className="setting-row">
                <div className="setting-info">
                  <h4>Mute Media While Recording</h4>
                  <p>Automatically mute speakers while holding hotkey, unmute on release</p>
                </div>
                <button
                  className={`switch ${muteWhileRec ? "on" : ""}`}
                  onClick={() => syncSettings(rawMode, preferLocal, !muteWhileRec, audioChime)}
                  aria-label="Toggle Mute While Recording"
                />
              </div>
              <div className="setting-row">
                <div className="setting-info">
                  <h4>Sound Chimes</h4>
                  <p>Play subtle start and stop tones when dictation triggers</p>
                </div>
                <button
                  className={`switch ${audioChime ? "on" : ""}`}
                  onClick={() => syncSettings(rawMode, preferLocal, muteWhileRec, !audioChime)}
                  aria-label="Toggle Sound Chimes"
                />
              </div>
              <div className="setting-row">
                <div className="setting-info">
                  <h4>Start on Windows Login</h4>
                  <p>Launch LocalFlow silently into System Tray when Windows starts</p>
                </div>
                <button
                  className={`switch ${autostart ? "on" : ""}`}
                  onClick={toggleAutostart}
                  aria-label="Toggle Start on Windows Login"
                />
              </div>
            </div>

            <div className="group-label">Dictation privacy</div>
            <div className="group-card">
              <div className="setting-row">
                <div className="setting-info">
                  <h4>Private dictation</h4>
                  <p>Keep formatting local. Skip history and correction learning for new dictations. Existing entries stay saved.</p>
                </div>
                <button className={privateMode ? "switch on" : "switch"}
                  role="switch" aria-checked={privateMode} aria-label="Private dictation"
                  onClick={() => syncSettings(rawMode, preferLocal, muteWhileRec, audioChime, !privateMode)} />
              </div>
            </div>
            <div className="group-label">AI Formatting</div>
            <div className="group-card">
              <div className="setting-row">
                <div className="setting-info">
                  <h4>Raw Mode</h4>
                  <p>Skip tone, question, and list formatting — paste direct speech-to-text</p>
                </div>
                <button
                  className={`switch ${rawMode ? "on" : ""}`}
                  onClick={() => syncSettings(!rawMode, preferLocal)}
                  aria-label="Toggle Raw Mode"
                />
              </div>
              <div className="setting-row">
                <div className="setting-info">
                  <h4>Force 100% Offline LLM</h4>
                  <p>Use local Ollama (qwen2.5:1.5b) instead of Groq even when online</p>
                </div>
                <button
                  className={`switch ${preferLocal ? "on" : ""}`}
                  onClick={() => syncSettings(rawMode, !preferLocal)}
                  aria-label="Toggle Offline LLM"
                />
              </div>
            </div>

            <div className="group-label">Groq API Keys (Primary + Fallback)</div>
            <div className="group-card">
              <div className="setting-row">
                <div className="setting-info" style={{ flex: 1 }}>
                  <h4>Primary Groq Key</h4>
                  <p>{key1Mask ? `Active: ${key1Mask}` : "Free key from console.groq.com (1,000 req/day)"}</p>
                </div>
                <input
                  type="password"
                  className="input"
                  style={{ width: 240 }}
                  placeholder={key1Mask || "gsk_... (Primary Groq Key)"}
                  value={groqKey1}
                  onChange={(e) => setGroqKey1(e.target.value)}
                />
              </div>
              <div className="setting-row">
                <div className="setting-info" style={{ flex: 1 }}>
                  <h4>Fallback Groq Key #2 (Optional)</h4>
                  <p>{key2Mask ? `Active: ${key2Mask}` : "Used automatically if Primary hits rate limit (2,000/day total)"}</p>
                </div>
                <input
                  type="password"
                  className="input"
                  style={{ width: 240 }}
                  placeholder={key2Mask || "gsk_... (Backup Groq Key #2)"}
                  value={groqKey2}
                  onChange={(e) => setGroqKey2(e.target.value)}
                />
              </div>
              <div className="setting-row">
                <div className="setting-info">
                  <p>Encrypted for your Windows account with DPAPI</p>
                </div>
                <button className="btn btn-primary" onClick={saveGroqKeys}>
                  {keysSaved ? "Saved!" : "Save Keys"}
                </button>
              </div>
            </div>

            <div className="group-label">Appearance</div>
            <div className="group-card">
              <div className="setting-row">
                <div className="setting-info">
                  <h4>Theme</h4>
                  <p>Obsidian Mint (dark) or Paper Teal (light)</p>
                </div>
                <div className="segmented">
                  <button
                    className={`seg-btn ${theme === "dark" ? "active" : ""}`}
                    onClick={() => setTheme("dark")}
                  >
                    Obsidian
                  </button>
                  <button
                    className={`seg-btn ${theme === "light" ? "active" : ""}`}
                    onClick={() => setTheme("light")}
                  >
                    Paper
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}

        {section === "about" && (
          <div>
            <div className="page-header">
              <div>
                <h1 className="page-title">About LocalFlow</h1>
                <p className="page-sub">Local-first Windows voice dictation & tone formatting</p>
              </div>
            </div>

            <div className="group-card">
              <div className="setting-row">
                <div className="setting-info">
                  <h4>Speech-to-Text Engine</h4>
                  <p>faster-whisper (distil-large-v3 int8_float16) + Silero VAD</p>
                </div>
                <span className="chip fast">{health ? String(health.stt_provider) : "Offline"}</span>
              </div>
              <div className="setting-row">
                <div className="setting-info">
                  <h4>Formatting Pipeline</h4>
                  <p>App-aware tone (Code / Chat / Email) + automatic list & question detection</p>
                </div>
                <span className="chip">{privateMode ? "Private dictation" : rawMode ? "Raw" : preferLocal || !health?.groq_configured ? "Local formatting" : "Groq with local fallback"}</span>
              </div>
              <div className="setting-row">
                <div className="setting-info">
                  <h4>Native Shell</h4>
                  <p>Tauri v2 (Rust) • WH_KEYBOARD_LL • WASAPI • Win32 SendInput</p>
                </div>
                <span className="chip">v2.0.3</span>
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
