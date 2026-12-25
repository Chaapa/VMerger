import { useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  Check,
  ChevronRight,
  CircleCheck,
  Cloud,
  Cpu,
  ExternalLink,
  KeyRound,
  LoaderCircle,
  RefreshCw,
  X,
} from "lucide-react";
import { api } from "./api";
import { LocalModels } from "./LocalModels";
import {
  choices,
  describe,
  providers,
  type CloudRoute,
  type Method,
  type Provider,
} from "./modelRoutes";
import "./models.css";

type Status = {
  enabled: boolean;
  connected: boolean;
  chatgpt: boolean;
  profiles: string[];
  client: string;
  keys: string[];
  can_sign_in: boolean;
};
type Model = { id: string; name: string };
type Props = {
  route: CloudRoute | null;
  onChange: (c: CloudRoute | null) => void;
  onClose: () => void;
  mode: string;
  optional: boolean;
  refreshDesktop?: () => Promise<void>;
};
const usage = "https://chatgpt.com/settings/usage";

export function ModelCard({
  route,
  open,
  mode,
  desktop,
}: {
  route: CloudRoute | null;
  open: () => void;
  mode: string;
  desktop: boolean;
}) {
  return (
    <button className="model-card" onClick={open}>
      <div className="model-top">
        <div className="model-emblem">
          {route ? <Cloud size={22} /> : <Cpu size={22} />}
        </div>
        <ArrowUpRight size={20} />
      </div>
      <div>
        <h2>{route ? describe(route) : "Edit with AI"}</h2>
        <p>
          {route
            ? route.model
            : desktop
              ? "Add Whisper and Qwen on this PC or connect ChatGPT, Claude or Gemini."
              : "Use ChatGPT, Claude, Gemini and more for a first cut."}
        </p>
      </div>
      <div className="model-bottom">
        <span>
          {route ? "Change model" : "Choose model"} <ChevronRight size={16} />
        </span>
        <small>{route ? "Cloud drafts" : mode}</small>
      </div>
    </button>
  );
}

export function ManageUsage() {
  return (
    <a className="usage-link" href={usage} target="_blank" rel="noreferrer">
      Manage usage <ExternalLink size={13} />
    </a>
  );
}

export function ModelHub({
  route,
  onChange,
  onClose,
  mode,
  optional,
  refreshDesktop,
}: Props) {
  const [local, setLocal] = useState(!!refreshDesktop && !route);
  const modal = useRef<HTMLDialogElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const [status, setStatus] = useState<Status>();
  const [choice, setChoice] = useState<Provider>(route?.choice ?? "openai");
  const [method, setMethod] = useState<Method>(
    route?.method ?? (location.hostname === "127.0.0.1" ? "chatgpt" : "router"),
  );
  const [model, setModel] = useState(
    route?.model ?? (method === "router" ? providers.openai.route : ""),
  );
  const [catalog, setCatalog] = useState<Model[]>([]);
  const [profile, setProfile] = useState(route?.profile ?? "");
  const [waiting, setWaiting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [welcome, setWelcome] = useState(false);
  const popup = useRef<Window | null>(null);
  const current = providers[choice];
  const account = method !== "key";
  const gpt = method === "chatgpt";
  const linked = !!(gpt
    ? status?.chatgpt
    : account
      ? status?.connected
      : status?.keys.includes(choice));
  const pending = waiting || busy;
  function select(id: Provider, m: Method) {
    setLocal(false);
    setChoice(id);
    setMethod(m);
    setError("");
    setWelcome(false);
    const existing = route?.choice === id && route.method === m;
    setModel(
      existing
        ? route.model
        : m === "key"
          ? providers[id].direct
          : m === "router"
            ? providers[id].route
            : (catalog[0]?.id ?? ""),
    );
  }
  async function refresh() {
    const s = await api<Status>("/cloud/account");
    setStatus(s);
    setProfile((old) =>
      s.profiles.includes(old) ? old : s.client || s.profiles[0] || "",
    );
    return s;
  }
  useEffect(() => {
    const dialog = modal.current!;
    dialog.showModal();
    let live = true;
    api<Status>("/cloud/account")
      .then((s) => {
        if (!live) return;
        setStatus(s);
        setProfile(s.client || s.profiles[0] || "");
        if (!s.can_sign_in && gpt && !local) select("openai", "router");
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
      dialog.close();
    };
  }, []);
  useEffect(() => {
    if (!waiting) return;
    let live = true,
      checking = false;
    const end = Date.now() + 600000;
    const check = async () => {
      if (!live || checking) return;
      checking = true;
      try {
        const s = await api<Status>("/cloud/account");
        if (!live) return;
        if (gpt ? s.chatgpt : s.connected) {
          setStatus(s);
          setWaiting(false);
          setProfile(s.client);
          if (gpt) {
            let first = true;
            try {
              first = !localStorage.getItem("vmerger.gptWelcome");
            } catch {}
            setWelcome(first);
          }
        } else if (Date.now() > end) {
          setWaiting(false);
          setError("Sign-in was closed or expired. Try again.");
        }
      } catch (e) {
        if (live) {
          setWaiting(false);
          setError((e as Error).message);
        }
      } finally {
        checking = false;
      }
    };
    window.addEventListener("focus", check);
    const timer = setInterval(check, 1600);
    return () => {
      live = false;
      clearInterval(timer);
      window.removeEventListener("focus", check);
    };
  }, [waiting, gpt]);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    if (local || !gpt || !status?.chatgpt) return;
    let live = true;
    setCatalog([]);
    setError("");
    api<Model[]>("/cloud/models")
      .then((list) => {
        if (!live) return;
        setCatalog(list);
        setModel((old) =>
          list.some((m) => m.id === old) ? old : (list[0]?.id ?? ""),
        );
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
    };
  }, [gpt, status?.client, status?.chatgpt, reload, local]);
  function matches(m: Method, id: Provider) {
    return route?.method === m && (m !== "key" || id === route.choice);
  }
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function enable() {
    if (!status?.enabled) await api("/cloud/enable", { method: "POST" });
  }
  function login() {
    const tab = window.open("about:blank", "_blank");
    if (!tab) {
      setError("Allow this window to open a sign-in tab.");
      return;
    }
    tab.opener = null;
    popup.current = tab;
    void run(async () => {
      try {
        await enable();
        const query = new URLSearchParams({
          provider: gpt ? "chatgpt" : "openrouter",
          profile: gpt ? profile : "",
        });
        const result = await api<{ url: string }>("/cloud/connect?" + query, {
          method: "POST",
        });
        tab.location.replace(result.url);
        setWaiting(true);
      } catch (e) {
        tab.close();
        throw e;
      }
    });
  }
  function disconnect(target: string) {
    void run(async () => {
      const cancelling = target === "pending";
      if (cancelling) {
        setWaiting(false);
        popup.current?.close();
      }
      if (!cancelling && (target === "all" || matches(method, choice)))
        onChange(null);
      try {
        await api("/cloud/account?target=" + target, { method: "DELETE" });
      } finally {
        await refresh();
      }
      if (target === "all") onClose();
    });
  }
  const save = () =>
    void run(async () => {
      if (!account && !linked) {
        const key = field.current?.value.trim();
        if (!key) {
          setError("Enter your " + current.vendor + " API key.");
          field.current?.focus();
          return;
        }
        await enable();
        await api("/cloud/key", {
          method: "POST",
          body: JSON.stringify({ provider: choice, key }),
        });
        if (field.current) field.current.value = "";
      }
      onChange({
        choice,
        method,
        model: model.trim(),
        profile: gpt ? status?.client || "" : "",
      });
      onClose();
    });
  const connected = !!(
    status &&
    (status.chatgpt || status.connected || status.keys.length)
  );
  const showGPT = choice === "openai" && status?.can_sign_in !== false;
  return (
    <dialog
      className="model-hub"
      ref={modal}
      aria-labelledby="model-title"
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) onClose();
      }}
      onClick={(e) => {
        if (e.target === modal.current && !busy) onClose();
      }}
    >
      <div className="hub-inside">
        <header>
          <div>
            <h2 id="model-title">AI models</h2>
            <p>
              {refreshDesktop
                ? "Add local models or connect a cloud service. You can change this anytime."
                : "Choose who suggests the first cut. You review it before export."}
            </p>
          </div>
          <button
            className="icon-button"
            aria-label="Close AI models"
            disabled={busy}
            onClick={onClose}
          >
            <X size={20} />
          </button>
        </header>
        <div className="hub-body">
          <div
            className="provider-list"
            role="group"
            aria-label="Choose a provider"
          >
            {refreshDesktop && (
              <button
                disabled={pending}
                aria-pressed={local}
                onClick={() => setLocal(true)}
              >
                <span className="model-mark">
                  <Cpu size={16} />
                </span>
                On this PC
              </button>
            )}
            {choices.map((id) => (
              <button
                key={id}
                disabled={pending}
                aria-pressed={!local && id === choice}
                onClick={() =>
                  select(
                    id,
                    id === route?.choice
                      ? route.method
                      : status?.keys.includes(id)
                        ? "key"
                        : id === "openai" && status?.can_sign_in
                          ? "chatgpt"
                          : "router",
                  )
                }
              >
                <span aria-hidden className={"model-mark mark-" + id}>
                  {providers[id].name.slice(0, 1)}
                </span>
                {providers[id].name}
                {(status?.keys.includes(id) ||
                  (id === "openai" && status?.chatgpt) ||
                  (id === "openrouter" && status?.connected)) && (
                  <span className="online-dot" title="Connected" />
                )}
              </button>
            ))}
          </div>
          {local && refreshDesktop ? (
            <LocalModels refresh={refreshDesktop} />
          ) : (
            <div className="hub-config">
              <h3>
                {current.name}
                <span>{current.vendor !== current.name && current.vendor}</span>
              </h3>
              <div
                className="route-switch"
                aria-label="Connection method"
                role="group"
              >
                {showGPT && (
                  <button
                    disabled={pending}
                    aria-pressed={gpt}
                    onClick={() => select(choice, "chatgpt")}
                  >
                    ChatGPT
                  </button>
                )}
                <button
                  disabled={pending}
                  aria-pressed={method === "router"}
                  onClick={() => select(choice, "router")}
                >
                  {choice === "openrouter" ? "Account" : "OpenRouter"}
                </button>
                <button
                  disabled={pending}
                  aria-pressed={!account}
                  onClick={() => select(choice, "key")}
                >
                  <KeyRound size={14} /> API key
                </button>
              </div>
              <p className="method-explain">
                {gpt
                  ? "Use an eligible ChatGPT plan or credits for this draft."
                  : account
                    ? "Sign in with OpenRouter to use " +
                      current.name +
                      ". OpenRouter handles billing."
                    : "Use a key issued by " +
                      current.vendor +
                      ". This computer keeps it in memory for up to one hour."}
              </p>
              {linked ? (
                <div className="connected-state">
                  <span>
                    <CircleCheck size={16} />
                    {account
                      ? gpt
                        ? "Using ChatGPT plan"
                        : "OpenRouter connected"
                      : "Key saved for this session"}
                  </span>
                  <button
                    disabled={pending}
                    onClick={() =>
                      disconnect(
                        gpt
                          ? "chatgpt"
                          : account
                            ? "openrouter"
                            : "key-" + choice,
                      )
                    }
                  >
                    {account ? "Disconnect" : "Remove key"}
                  </button>
                </div>
              ) : account ? (
                <div className="sign-account">
                  {gpt && !!status?.profiles.length && (
                    <label>
                      ChatGPT account
                      <select
                        value={profile}
                        disabled={pending}
                        onChange={(e) => setProfile(e.target.value)}
                      >
                        {status.profiles.map((id, i) => (
                          <option key={id} value={id}>
                            Account {i + 1}
                          </option>
                        ))}
                        <option value="">Add an account</option>
                      </select>
                    </label>
                  )}
                  {waiting ? (
                    <div className="row">
                      <LoaderCircle className="spin" size={16} /> Finish sign-in
                      in your browser.
                      <button onClick={() => disconnect("pending")}>
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <button
                      className={gpt ? "gpt-login" : "secondary"}
                      disabled={!status || busy}
                      onClick={login}
                    >
                      {gpt ? (
                        "Continue with ChatGPT"
                      ) : (
                        <>
                          Sign in with OpenRouter <ExternalLink size={15} />
                        </>
                      )}
                    </button>
                  )}
                </div>
              ) : (
                <label>
                  {current.vendor} API key
                  <input
                    key={choice}
                    disabled={busy}
                    type="password"
                    autoComplete="off"
                    placeholder="Paste your key"
                    ref={field}
                    maxLength={4096}
                  />
                </label>
              )}
              {welcome && gpt && linked && (
                <div className="gpt-welcome" role="alert">
                  <strong>You're using your ChatGPT plan</strong>
                  <p>
                    Eligible requests use your plan or credits. You can manage
                    usage in ChatGPT settings.
                  </p>
                  <button
                    className="secondary"
                    onClick={() => {
                      try {
                        localStorage.setItem("vmerger.gptWelcome", "1");
                      } catch {}
                      setWelcome(false);
                    }}
                  >
                    Got it
                  </button>
                </div>
              )}
              {gpt ? (
                linked && (
                  <>
                    <div className="account-model">
                      <label>
                        Model
                        <select
                          aria-label="ChatGPT model"
                          value={model}
                          disabled={!catalog.length || pending}
                          onChange={(e) => setModel(e.target.value)}
                        >
                          {!catalog.length && (
                            <option>
                              {error
                                ? "No models available"
                                : "Loading models…"}
                            </option>
                          )}
                          {catalog.map((m) => (
                            <option key={m.id} value={m.id}>
                              {m.name}
                            </option>
                          ))}
                        </select>
                      </label>
                      <button
                        className="secondary"
                        aria-label="Refresh models"
                        disabled={pending}
                        onClick={() => setReload((r) => r + 1)}
                      >
                        <RefreshCw size={16} />
                      </button>
                    </div>
                    <ManageUsage />
                  </>
                )
              ) : (
                <label>
                  Model ID
                  <input
                    maxLength={120}
                    value={model}
                    disabled={pending}
                    onChange={(e) => setModel(e.target.value)}
                    list={choice === "openrouter" ? "model-list" : undefined}
                  />
                </label>
              )}
              {choice === "openrouter" && (
                <datalist id="model-list">
                  {choices
                    .filter((id) => id !== "openrouter")
                    .map((id) => (
                      <option key={id} value={providers[id].route} />
                    ))}
                </datalist>
              )}
              {error && (
                <p role="alert" className="error">
                  {error}
                </p>
              )}
              <div className="hub-apply">
                <small>
                  {optional ? "Cloud drafts are optional. " : ""}Only approved
                  requests send project data.{" "}
                  {account
                    ? "Sign-in lasts up to one hour."
                    : "Key access is checked on your first request."}
                </small>
                <button
                  className="primary"
                  disabled={
                    pending ||
                    !status ||
                    (account && !linked) ||
                    !model.trim() ||
                    (gpt && !catalog.some((m) => m.id === model)) ||
                    !/^[a-zA-Z0-9._:/-]{1,120}$/.test(model.trim())
                  }
                  onClick={save}
                >
                  {busy ? (
                    <LoaderCircle className="spin" size={16} />
                  ) : (
                    <Check size={16} />
                  )}
                  Use for cloud drafts
                </button>
              </div>
            </div>
          )}
        </div>
        <footer>
          <span>
            <Cpu size={16} />
            {mode}
            {optional && " stays available"}
          </span>
          {(route || connected || (optional && status?.enabled)) && (
            <button disabled={pending} onClick={() => disconnect("all")}>
              {optional ? "Use local only" : "Disconnect all"}
            </button>
          )}
        </footer>
      </div>
    </dialog>
  );
}
