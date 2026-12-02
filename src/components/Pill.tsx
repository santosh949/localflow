import { useEffect, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import { invoke } from "@tauri-apps/api/core";

type PillState = "idle" | "listening" | "processing" | "done" | "error";

interface PillPayload {
  state: PillState;
  label?: string;
  text?: string;
  copy_only?: boolean;
  rms?: number;
}

const BAR_WEIGHTS = [0.24, 0.4, 0.58, 0.78, 0.94, 1.0, 0.94, 0.78, 0.58, 0.4, 0.24];

const WaveBadgeIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round">
    <line x1="4" y1="9" x2="4" y2="15" />
    <line x1="9" y1="5" x2="9" y2="19" />
    <line x1="14" y1="8" x2="14" y2="16" />
    <line x1="19" y1="10" x2="19" y2="14" />
  </svg>
);

const CloseIcon = () => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round">
    <line x1="18" y1="6" x2="6" y2="18" />
    <line x1="6" y1="6" x2="18" y2="18" />
  </svg>
);

export function Pill() {
  const [state, setState] = useState<PillState>("idle");
  const [label, setLabel] = useState("Ready");
  const [lastText, setLastText] = useState("");
  const [copyOnly, setCopyOnly] = useState(false);
  const [copied, setCopied] = useState(false);
  const [rms, setRms] = useState(0);

  useEffect(() => {
    const unlistenState = listen<PillPayload>("pill-state", (e) => {
      setState(e.payload.state);
      if (e.payload.label) setLabel(e.payload.label);
      if (typeof e.payload.text === "string") setLastText(e.payload.text);
      setCopyOnly(Boolean(e.payload.copy_only));
      if (e.payload.state !== "done") setCopied(false);
      if (typeof e.payload.rms === "number") setRms(e.payload.rms);
    });

    const unlistenRms = listen<{ rms: number }>("audio-rms", (e) => {
      setRms(e.payload.rms);
    });

    return () => {
      unlistenState.then((fn) => fn());
      unlistenRms.then((fn) => fn());
    };
  }, []);

  const db = 20 * Math.log10(Math.max(rms, 1e-5));
  const norm = Math.min(1, Math.max(0.14, (db + 58) / 44));

  const handleCopy = async () => {
    if (!lastText) return;
    await navigator.clipboard.writeText(lastText);
    setCopied(true);
    setTimeout(() => {
      invoke("hide_pill").catch(() => {});
    }, 600);
  };

  const handleClose = () => {
    invoke("hide_pill").catch(() => {});
  };

  const showCopyCard = state === "done" && copyOnly && Boolean(lastText);

  if (showCopyCard) {
    return (
      <div className="pill-stage">
        <div className="pill-expanded-card">
          <div className="pill-exp-top">
            <span className="pill-exp-icon">
              <WaveBadgeIcon />
            </span>
            <span className="pill-exp-hint">Select a textbox first, then dictate</span>
            <button
              className="pill-exp-close"
              onClick={handleClose}
              aria-label="Close preview"
              title="Close"
            >
              <CloseIcon />
            </button>
          </div>
          <div className="pill-exp-body">{lastText}</div>
          <div className="pill-exp-actions">
            <button className="pill-exp-copy" onClick={handleCopy}>
              {copied ? "Copied!" : "Copy"}
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="pill-stage">
      <div className={`pill-card ${state}`}>
        <div className="pill-left">
          <span className={`pill-dot ${state}`} />
          <span className="pill-label">{label}</span>
        </div>
        <div className="wave-bars">
          {BAR_WEIGHTS.map((w, i) => {
            const h = state === "listening" ? Math.max(3, Math.round(norm * w * 22)) : 3;
            return (
              <div
                key={i}
                className="wave-bar"
                style={{
                  height: `${h}px`,
                  opacity: state === "listening" ? 0.98 : 0.25,
                }}
              />
            );
          })}
        </div>
      </div>
    </div>
  );
}
