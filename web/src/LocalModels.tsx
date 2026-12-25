import { useEffect, useState } from "react";
import { Check, Download, Film, Mic, RefreshCw } from "lucide-react";
import { api } from "./api";

type Setup = {
  installed: boolean;
  enabled: boolean;
  running: boolean;
  cancelling: boolean;
  percent: number;
  error: string;
};

export function LocalModels({ refresh }: { refresh: () => Promise<void> }) {
  const [state, setState] = useState<Setup>();
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    if (pending) return;
    let active = true;
    let timer: number;
    async function read() {
      try {
        const next = await api<Setup>("/local-models");
        if (!active) return;
        setState(next);
        if (next.running) timer = window.setTimeout(read, 1000);
      } catch (e) {
        if (active) setError((e as Error).message);
      }
    }
    read();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [pending, retry]);

  async function change(action: "install" | "cancel" | "enable" | "disable") {
    setPending(true);
    setError("");
    try {
      const next = await api<Setup>("/local-models", {
        method: "POST",
        body: JSON.stringify({ action }),
      });
      setState(next);
      if (action === "enable" || action === "disable") await refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="hub-config local-setup">
      <h3>Whisper + Qwen</h3>
      <p className="method-explain">
        Make an automatic cut on this PC. Your clips stay here. No account or
        API key needed.
      </p>
      <div className="local-features">
        <div>
          <Mic size={18} />
          <span>
            <b>Whisper</b> finds speech and pauses in Russian dialogue.
          </span>
        </div>
        <div>
          <Film size={18} />
          <span>
            <b>Qwen 2B</b> reviews frames to choose shots for your story.
          </span>
        </div>
      </div>
      <div className="hub-apply">
        {(error || state?.error) && (
          <p className="error" role="alert">
            {error || state?.error}
          </p>
        )}
        {!state || (error && state.running) ? (
          error ? (
            <button
              className="secondary"
              onClick={() => {
                setError("");
                setRetry(retry + 1);
              }}
            >
              Check again
            </button>
          ) : (
            <p role="status">Checking installed models…</p>
          )
        ) : state.running ? (
          <>
            <label className="local-progress">
              <span role="status">
                {state.cancelling
                  ? "Cancelling…"
                  : state.percent === 100
                    ? "Verifying files…"
                    : "Downloading models…"}{" "}
                <b>{state.percent}%</b>
              </span>
              <progress
                max={100}
                value={state.percent}
                aria-label="Model setup"
              />
            </label>
            <small>
              You can close this panel and keep editing. Leave VMerger running.
            </small>
            <button
              className="secondary"
              disabled={pending || state.cancelling || state.percent === 100}
              onClick={() => change("cancel")}
            >
              Cancel download
            </button>
          </>
        ) : state.enabled ? (
          <>
            <div className="connected-state">
              <span>
                <Check size={16} />
                On-device AI is on
              </span>
            </div>
            <small>
              Open a project and choose Timeline → Auto montage. Turning AI off
              keeps your downloads.
            </small>
            <button
              className="secondary"
              disabled={pending}
              onClick={() => change("disable")}
            >
              Turn off on-device AI
            </button>
          </>
        ) : state.installed ? (
          <>
            <div className="connected-state">
              <span>
                <Check size={16} />
                Installed on this PC
              </span>
            </div>
            <small>
              Enable local AI for this session. You can turn it off here anytime
              between edits.
            </small>
            <button
              className="primary"
              disabled={pending}
              onClick={() => change("enable")}
            >
              Use for auto montage
            </button>
          </>
        ) : (
          <>
            <small>
              Allow 6 GB of free space. VMerger downloads the models and Windows
              tools from Hugging Face and GitHub, then verifies each file.
            </small>
            <button
              className="primary"
              disabled={pending}
              onClick={() => change("install")}
            >
              {state.error ? <RefreshCw size={17} /> : <Download size={17} />}
              {state.error ? "Retry download" : "Download models · 3.27 GB"}
            </button>
          </>
        )}
      </div>
    </div>
  );
}
