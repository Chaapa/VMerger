import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowDownToLine,
  ArrowLeft,
  ArrowUp,
  BarChart3,
  Check,
  Bot,
  ChevronRight,
  Film,
  FolderOpen,
  LoaderCircle,
  LogOut,
  MessageCircle,
  Moon,
  Plus,
  Sparkles,
  Sun,
  Upload,
  X,
} from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { Project, Snapshot, SavedSong, Asset } from "./types";
import { percentile, summarize } from "./metrics";
import "./style.css";
import { Timeline } from "./Timeline";
import { JobProgress } from "./JobProgress";
import { ModelCard, ModelHub } from "./ModelHub";
import {
  describe,
  restoreChoice,
  rememberChoice,
  type CloudRoute,
} from "./modelRoutes";

import { api, ApiError, durationLabel } from "./api";
import { readPreference, savePreference } from "./preferences";

function startHandoff() {
  const params = new URLSearchParams(location.hash.slice(1));
  if (!params.has("launch")) return;
  history.replaceState(null, "", location.pathname);
  return api("/session/desktop", {
    method: "POST",
    body: JSON.stringify({ token: params.get("launch") }),
  });
}
// One exchange per document, including under React Strict Mode.
const showModels =
  new URLSearchParams(location.hash.slice(1)).get("models") === "1";
const handoff = startHandoff();
const authParams = new URLSearchParams(location.search);
const gptReturn = location.pathname === "/auth/callback";
const isReturn = gptReturn || authParams.has("code") || authParams.has("error");
if (isReturn) history.replaceState(null, "", "/");
const cloudSignIn =
  isReturn && authParams.has("state")
    ? api("/cloud/complete", {
        method: "POST",
        body: JSON.stringify({
          code: authParams.get("code") || "",
          denied: authParams.has("error"),
          client_id: authParams.get("client_id") || "",
          state: authParams.get("state"),
        }),
      })
    : null;

function SignInResult() {
  const [message, setMessage] = useState(
    cloudSignIn
      ? gptReturn
        ? "Connecting to ChatGPT…"
        : "Connecting to OpenRouter…"
      : "Sign-in cancelled. Return to the editor to try again.",
  );
  useEffect(() => {
    cloudSignIn
      ?.then(() =>
        setMessage("Connected. Close this tab and return to the editor."),
      )
      .catch((e) => setMessage(e.message));
  }, []);
  return (
    <main className="login">
      <section className="login-card">
        <h1>VMerger</h1>
        <p role="status" className="muted">
          {message}
        </p>
        <button className="primary" onClick={() => window.close()}>
          Close window
        </button>
      </section>
    </main>
  );
}

const seconds = (us: number) => {
  const n = Math.round(us / 1e6);
  return `${Math.floor(n / 60)}:${String(n % 60).padStart(2, "0")}`;
};
const labels: Record<string, string> = {
  imported: "Awaiting analysis",
  ready: "Ready",
  processing: "Analyzing",
  planning: "Planning",
  rendering: "Rendering",
  queued: "Queued",
  running: "Running",
  succeeded: "Ready",
  failed: "Failed",
  cancelled: "Cancelled",
};
const operations: Record<string, string> = {
  analyze_asset: "Analyzing video",
  apply_message: "Developing story",
  build_project: "Assembling montage",
  render_version: "Rendering video",
  reindex_embeddings: "Updating semantic search",
};
const aiRoles: Record<string, string> = {
  analyst: "Video analyst",
  director: "Director",
  music: "Music agent",
  editor: "Editor",
  reviewer: "Reviewer",
  embedding: "Semantic search",
};

type CatalogResult = {
  style: string;
  unavailable: string[];
  tracks: {
    title: string;
    artist: string;
    source: string;
    url: string;
    rights: string;
    license_url: string;
    seconds: number;
  }[];
};

function MusicSearch({
  onConfirm,
  genre,
}: {
  onConfirm: (note: string) => void;
  genre: string;
}) {
  const [style, setStyle] = useState(genre);
  const [includeOnline, setIncludeOnline] = useState(
    () => readPreference("vmerger.searchCatalogs") === "yes",
  );
  const [result, setResult] = useState<CatalogResult>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (genre) {
      setStyle(genre);
      void find(includeOnline, genre);
    }
  }, [genre]);
  async function find(online: boolean, requested = style) {
    setLoading(true);
    setError("");
    setResult(undefined);
    try {
      setResult(
        await api<CatalogResult>("/music/search", {
          method: "POST",
          body: JSON.stringify({ style: requested, online }),
        }),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Music search failed");
    } finally {
      setLoading(false);
    }
  }
  return (
    <div className="music-search">
      <div className="music-form">
        <label>
          Music style
          <input
            value={style}
            maxLength={100}
            disabled={loading}
            onChange={(e) => {
              setStyle(e.target.value);
              setResult(undefined);
              setError("");
            }}
            placeholder="Korean rap, hip hop, trap, jazz…"
          />
        </label>
        <button
          className="secondary"
          disabled={!style.trim() || loading}
          onClick={() => find(false)}
        >
          Local picks
        </button>
        <button
          className="primary"
          disabled={!style.trim() || loading}
          onClick={() => find(true)}
        >
          Search online
        </button>
      </div>
      <label className="auto-check">
        <input
          type="checkbox"
          checked={includeOnline}
          onChange={(e) => {
            const next = e.target.checked;
            setIncludeOnline(next);
            savePreference("vmerger.searchCatalogs", next ? "yes" : "no");
            if (next && style.trim() && !loading) void find(true);
          }}
          disabled={loading}
        />
        Include online results when I open music search from Auto montage
      </label>
      <p>
        Online search sends only a genre tag to Openverse and ccMixter. Check
        the original track and license before choosing an audio file.
      </p>
      <div aria-live="polite">
        {loading && "Searching…"}
        {error}
        {result && (
          <p>
            {result.tracks.length} results for {result.style}
            {!!result.unavailable.length &&
              " · Unavailable catalogs · " + result.unavailable.join(", ")}
          </p>
        )}
      </div>
      {result?.tracks.map((t) => (
        <div className="catalog-track" key={t.url}>
          <div>
            <a href={t.url} target="_blank" rel="noopener noreferrer">
              {t.artist} — {t.title} ↗
            </a>
            <p>
              {t.source} · {seconds(t.seconds * 1e6)} ·{" "}
              <a href={t.license_url} target="_blank" rel="noopener noreferrer">
                {t.rights} ↗
              </a>
            </p>
          </div>
          <button
            className="secondary"
            onClick={() =>
              onConfirm(
                [
                  t.artist + " — " + t.title,
                  t.url,
                  t.rights,
                  t.license_url,
                ].join(" · "),
              )
            }
          >
            I checked the rights · Fill note
          </button>
        </div>
      ))}
    </div>
  );
}

function App() {
  const [modelsOpen, setModelsOpen] = useState(showModels);
  const [route, setRoute] = useState<CloudRoute | null>(null);
  const changeRoute = (value: CloudRoute | null) => {
    setRoute(value);
    rememberChoice(value);
  };
  const [signedIn, setSignedIn] = useState(false);
  const [checking, setChecking] = useState(true);
  const [sessionBlocked, setSessionBlocked] = useState(false);
  const [token, setToken] = useState("");
  const [config, setConfig] = useState({
    edit_mode: "local_edit",
    cloud_enabled: false,
    cloud_optional: false,
    desktop_models: false,
    max_output_seconds: 900,
    max_clips: 300,
    saved_songs: [] as SavedSong[],
    collection_size: 0,
    collection_genres: [] as string[],
    visual_ai: false,
    ai_available: false,
    qwen_4b: false,
    qwen_8b: false,
    audio_ai: false,
    analysis_available: false,
    planning_available: false,
    embedding_available: false,
    analysis_mode: "",
    config_error: false,
    routes: {} as Record<
      string,
      {
        provider: string;
        model: string;
        configured: boolean;
        fallbacks?: { provider: string; model: string; configured: boolean }[];
      }
    >,
    max_project_assets: 128,
    max_upload_mb: 1024,
    max_asset_seconds: 600,
  });
  const [projects, setProjects] = useState<Project[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [storyId, setStoryId] = useState<string | null>(null);
  const [versionId, setVersionId] = useState<string | null>(null);
  const [tab, setTab] = useState<"edit" | "stories" | "metrics" | "sources">(
    "edit",
  );
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [prompt, setPrompt] = useState("");
  const [title, setTitle] = useState("");
  const [brief, setBrief] = useState("");
  const [creating, setCreating] = useState(false);
  const [firstVideos, setFirstVideos] = useState<File[]>([]);
  const projectFiles = useRef<HTMLInputElement>(null);
  const [dark, setDark] = useState(() => readPreference("theme") === "dark");
  const uploadInput = useRef<HTMLInputElement>(null);
  const musicInput = useRef<HTMLInputElement>(null);
  const [licenseNote, setLicenseNote] = useState("");
  const [suggestedGenre, setSuggestedGenre] = useState("");
  const [showMusic, setShowMusic] = useState(false);

  async function loadWorkspace(justSignedIn: boolean) {
    try {
      const current = await api<typeof config>("/config");
      setConfig(current);
      if (current.cloud_enabled) setRoute(restoreChoice());
      else changeRoute(null);
      setSignedIn(true);
    } catch (e) {
      // Only a 401 immediately after a successful login suggests a blocked cookie.
      if (justSignedIn && e instanceof ApiError && e.status === 401) {
        setSessionBlocked(true);
        return;
      }
      throw e;
    }
  }
  const refreshList = async () =>
    setProjects(await api<Project[]>("/projects"));
  const refresh = async (id = selected) => {
    if (id) setSnapshot(await api<Snapshot>(`/projects/${id}`));
  };
  const execute = async (label: string, action: () => Promise<void>) => {
    setError("");
    setBusy(label);
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  };
  useEffect(() => {
    const expired = () => {
      changeRoute(null);
      setModelsOpen(false);
      setSignedIn(false);
      setSnapshot(null);
      setProjects([]);
      setSelected(null);
    };
    window.addEventListener("session-expired", expired);
    Promise.resolve(handoff)
      .then(() => loadWorkspace(!!handoff))
      .catch((e) => {
        if (handoff || !(e instanceof ApiError) || e.status !== 401)
          setError(e.message);
      })
      .finally(() => setChecking(false));
    return () => window.removeEventListener("session-expired", expired);
  }, []);
  useEffect(() => {
    if (signedIn && !selected) refreshList().catch((e) => setError(e.message));
  }, [signedIn, selected]);
  useEffect(() => {
    if (!selected) return;
    let active = true;
    const load = () =>
      api<Snapshot>(`/projects/${selected}`)
        .then((data) => {
          if (active) setSnapshot(data);
        })
        .catch((e) => {
          if (active) setError(e.message);
        });
    load();
    const timer = window.setInterval(load, 2500);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [selected]);
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    savePreference("theme", dark ? "dark" : "light");
  }, [dark]);
  const openProject = (id: string) => {
    setLicenseNote("");
    setSuggestedGenre("");
    setShowMusic(false);
    setSelected(id);
    setSnapshot(null);
    setStoryId(null);
    setVersionId(null);
    setTab("edit");
    setError("");
  };
  const importFiles = async (project: string, files: File[], music = false) => {
    const skipped: string[] = [];
    let completed = 0;
    for (const [index, file] of files.entries()) {
      setBusy(`Importing ${index + 1} of ${files.length} · ${file.name}`);
      if (file.size > config.max_upload_mb * 1024 * 1024) {
        skipped.push(
          `${file.name} is ${Math.ceil(file.size / 1024 / 1024)} MiB. Maximum is ${config.max_upload_mb} MiB per file.`,
        );
        continue;
      }
      try {
        await api(
          `/projects/${project}/assets?name=${encodeURIComponent(file.name)}&license_note=${encodeURIComponent(music ? licenseNote : "")}`,
          {
            method: "POST",
            headers: { "Content-Type": "application/octet-stream" },
            body: file,
          },
        );
        completed++;
      } catch (e) {
        if (e instanceof ApiError && [413, 422].includes(e.status)) {
          skipped.push(`${file.name} · ${e.message}`);
          continue;
        }
        throw new Error(
          `${completed} of ${files.length} imported. Stopped at ${file.name}. ${(e as Error).message} ${skipped.join(" ")}`,
        );
      }
    }
    if (skipped.length)
      throw new Error(
        `${completed} of ${files.length} imported. Skipped ${skipped.length}. ${skipped.slice(0, 4).join(" ")}${skipped.length > 4 ? " …" : ""}`,
      );
  };
  const upload = async (files: FileList | File[], music = false) => {
    if (!selected) return;
    await execute("Uploading and checking files…", async () => {
      await importFiles(selected, Array.from(files), music);
      await refresh();
      setLicenseNote("");
      setShowMusic(false);
    });
  };
  const story = snapshot?.stories.find((s) => s.id === storyId);
  const versions =
    snapshot?.edit_versions.filter((v) => v.story_id === storyId) || [];
  const playingVersion = versionId || story?.current_version_id;
  const render = snapshot?.renders.find(
    (r) =>
      r.version_id === playingVersion &&
      r.status === "ready" &&
      r.purpose !== "preview",
  );
  const device = config.edit_mode === "on_device";
  const cloudDrafts = config.edit_mode === "cloud_drafts";
  const canChoose = config.cloud_optional || config.cloud_enabled;
  const openModels = () => setModelsOpen(true);
  const local = config.edit_mode === "local_edit" || cloudDrafts;
  const modeName = cloudDrafts
    ? "Cloud drafts"
    : device
      ? "Whisper + Qwen"
      : local
        ? "Local edit"
        : config.edit_mode === "local_ai"
          ? "Local AI"
          : "Cloud AI";
  const activeJobs =
    snapshot?.jobs.filter(
      (j) =>
        ["running", "queued"].includes(j.status) &&
        (device || !j.input.on_device) &&
        ((!local && !device) ||
          j.kind === "render_version" ||
          j.input.local_montage),
    ) || [];
  const messages =
    snapshot?.messages.filter((m) => m.story_id === storyId) || [];
  const lastJob = snapshot?.jobs.at(-1);
  const interrupted =
    device &&
    lastJob?.status === "failed" &&
    lastJob.kind === "build_project" &&
    lastJob.input.on_device
      ? snapshot?.messages.find(
          (m) =>
            m.id === lastJob.input.message_id &&
            m.role === "user" &&
            m.payload?.on_device,
        )
      : undefined;
  const repeat = interrupted?.payload?.montage;
  const retryMontage = () =>
    execute("Restarting local montage…", async () => {
      if (!repeat || !interrupted || !selected) return;
      await api(`/projects/${selected}/messages`, {
        method: "POST",
        body: JSON.stringify({
          request_id: crypto.randomUUID(),
          text: interrupted.text,
          story_id: interrupted.story_id,
          context_version_id: interrupted.context_version_id ?? null,
          on_device: true,
          montage: repeat,
        }),
      });
      await refresh();
    });
  const sample = () =>
    execute("Generating four sample clips on this computer…", async () => {
      const project = await api<Project>("/sample", { method: "POST" });
      await refreshList();
      openProject(project.id);
    });
  const send = (text: string) =>
    execute("Sending…", async () => {
      await api(`/projects/${selected}/messages`, {
        method: "POST",
        body: JSON.stringify({
          text,
          request_id: crypto.randomUUID(),
          story_id: storyId,
          context_version_id: story?.current_version_id || null,
        }),
      });
      setPrompt("");
      await refresh();
    });

  if (checking)
    return (
      <main className="login">
        <LoaderCircle className="spin" />
      </main>
    );
  if (sessionBlocked)
    return (
      <main className="login">
        <section className="login-card" role="alert">
          <h1>This window couldn’t keep you signed in</h1>
          <p className="muted">
            VMerger needs a session cookie. Return to the VMerger launcher and
            select <strong>Open in browser</strong>.
          </p>
          <small>
            With Docker, run the launcher again with <code>--browser</code>.
          </small>
        </section>
      </main>
    );
  if (!signedIn)
    return (
      <main className="login">
        <form
          className="login-card"
          onSubmit={(e) => {
            e.preventDefault();
            execute("Signing in…", async () => {
              await api("/session", {
                method: "POST",
                body: JSON.stringify({ token }),
              });
              setToken("");
              await loadWorkspace(true);
            });
          }}
        >
          <div className="brand">
            <span className="brand-icon">
              <Film size={22} />
            </span>{" "}
            VMerger
          </div>
          <h1>Open your workspace</h1>
          <p className="muted">
            On this computer, choose <strong>Open editor</strong> in the VMerger
            launcher. It signs you in automatically.
          </p>
          <details className="manual-login">
            <summary>Sign in manually</summary>
            <label>
              Workspace key
              <input
                autoComplete="current-password"
                type="password"
                value={token}
                onChange={(e) => setToken(e.target.value)}
              />
            </label>
            <button className="primary" disabled={!!busy || !token}>
              Open workspace <ChevronRight size={18} />
            </button>
            <small>
              On Windows, find the key under Service details. For a server, use
              the key from the administrator.
            </small>
          </details>
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
        </form>
      </main>
    );

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <button
          className="brand"
          onClick={() => {
            setSelected(null);
            setSnapshot(null);
          }}
        >
          <span className="brand-icon">
            <Film size={21} />
          </span>
          VMerger<span className="beta">5.5.1</span>
        </button>
        <p className="sidebar-label">WORKSPACE</p>
        <button
          className={`nav-item ${!selected ? "active" : ""}`}
          onClick={() => {
            setSelected(null);
            setSnapshot(null);
          }}
        >
          <FolderOpen size={19} /> My projects <span>{projects.length}</span>
        </button>
        <div className="sidebar-label row">
          PROJECTS
          <button
            className="icon-button"
            aria-label="New project"
            onClick={() => setCreating(true)}
          >
            <Plus size={15} />
          </button>
        </div>
        <div className="project-links">
          {projects.map((p) => (
            <button
              key={p.id}
              className={selected === p.id ? "selected" : ""}
              onClick={() => openProject(p.id)}
            >
              <span className="project-dot" />
              {p.title}
            </button>
          ))}
        </div>
        <div className="sidebar-bottom">
          <div className="storage-note">
            <span className="online-dot" />
            <div>
              Private storage
              <small>{modeName}</small>
            </div>
          </div>
          <div className="row">
            <span className="avatar">Y</span>
            <span>My workspace</span>
            <button
              className="icon-button"
              aria-label="Toggle theme"
              onClick={() => setDark(!dark)}
            >
              {dark ? <Sun size={17} /> : <Moon size={17} />}
            </button>
            <button
              className="icon-button"
              aria-label="Sign out"
              onClick={() =>
                execute("Signing out…", async () => {
                  await api("/session", { method: "DELETE" });
                  changeRoute(null);
                  setModelsOpen(false);
                  setSignedIn(false);
                  setSnapshot(null);
                })
              }
            >
              <LogOut size={17} />
            </button>
          </div>
        </div>
      </aside>
      <main className="main">
        <header className="topbar">
          <span className="breadcrumb">
            My workspace{" "}
            {selected && (
              <>
                <ChevronRight size={14} /> {snapshot?.title || "Loading…"}
              </>
            )}
          </span>
          {canChoose ? (
            <button
              className="models-trigger"
              onClick={openModels}
              aria-label="AI models"
            >
              <Bot size={17} />
              <span>{route ? describe(route) : "AI models"}</span>
              <ChevronRight size={14} />
            </button>
          ) : (
            <span className="private-label">
              <span className="online-dot" /> {modeName}
            </span>
          )}
        </header>
        {modelsOpen && canChoose && (
          <ModelHub
            mode={modeName}
            refreshDesktop={
              config.desktop_models
                ? async () => setConfig(await api<typeof config>("/config"))
                : undefined
            }
            optional={config.cloud_optional}
            route={route}
            onChange={changeRoute}
            onClose={() => setModelsOpen(false)}
          />
        )}
        {error && (
          <div role="alert" className="error-banner">
            {error}
            <button
              className="icon-button"
              onClick={() => setError("")}
              aria-label="Dismiss error"
            >
              <X size={16} />
            </button>
          </div>
        )}
        {busy && (
          <div className="busy-banner" role="status">
            <LoaderCircle className="spin" size={16} />
            {busy}
          </div>
        )}
        {!selected ? (
          <section className="overview">
            <div className="page-heading">
              <div>
                <h1>Your stories</h1>
                <p className="muted">
                  {projects.length
                    ? "Pick up where you left off or start a new project."
                    : "Create your first project with videos from this device."}
                </p>
              </div>
              <div className="row">
                {local && (
                  <button
                    className="secondary"
                    disabled={!!busy}
                    onClick={sample}
                  >
                    <Film size={16} />
                    Try sample
                  </button>
                )}
                <button className="primary" onClick={() => setCreating(true)}>
                  <Plus size={18} /> New project
                </button>
              </div>
            </div>
            <div className={canChoose ? "start-grid" : "start-grid single"}>
              {projects.length > 0 ? (
                <RecentProject project={projects[0]} open={openProject} />
              ) : (
                <div className="intro-card">
                  <div className="intro-symbol">
                    <Sparkles size={34} />
                  </div>
                  <div>
                    <h2>
                      {cloudDrafts
                        ? "Plan your first cut"
                        : local
                          ? "Explore the sample edit"
                          : "Turn individual moments into a story"}
                    </h2>
                    <p>
                      {cloudDrafts
                        ? "Review a proposed cut before you save it. Each cloud request needs your confirmation."
                        : device
                          ? "Whisper transcribes Russian speech. Qwen reviews the frames and dialogue on this PC."
                          : local
                            ? "Scripted sample · no AI"
                            : "Analyze your videos and describe the edit in chat."}
                    </p>
                    {!cloudDrafts && (
                      <div className="steps">
                        <span>
                          01 <b>{local ? "Create cut" : "Add footage"}</b>
                        </span>
                        <i />
                        <span>
                          02{" "}
                          <b>
                            {device
                              ? "Open Auto montage"
                              : local
                                ? "Lock the opening"
                                : "Describe your idea"}
                          </b>
                        </span>
                        <i />
                        <span>
                          03{" "}
                          <b>
                            {local
                              ? "Replace blue with yellow"
                              : "Watch your story"}
                          </b>
                        </span>
                      </div>
                    )}
                  </div>
                </div>
              )}
              {canChoose && (
                <ModelCard
                  route={route}
                  open={openModels}
                  mode={modeName}
                  desktop={config.desktop_models}
                />
              )}
            </div>
            <div className="section-heading">
              <h2>
                {projects.length > 1 ? "Other projects" : "Projects"}{" "}
                {projects.length > 1 && (
                  <span className="count">{projects.length - 1}</span>
                )}
              </h2>
              <span className="muted">Recently updated</span>
            </div>
            <div className="project-grid">
              {projects.slice(1).map((p, i) => (
                <button
                  className="project-card"
                  key={p.id}
                  onClick={() => openProject(p.id)}
                >
                  <div className={`card-cover cover-${i % 3}`}>
                    <ProjectCover project={p} enabled={i < 6} />
                    <span>
                      {p.video_count
                        ? `${p.video_count} videos · ${durationLabel((p.footage_us ?? 0) / 1e6)}`
                        : "Empty project"}
                    </span>
                  </div>
                  <div className="card-body">
                    <h3>{p.title}</h3>
                    <p>
                      {p.brief ||
                        (p.export_us ? "Export available" : "No exports yet")}
                    </p>
                    <footer>
                      {new Date(p.created_at).toLocaleDateString("en-US")}
                      <ChevronRight size={17} />
                    </footer>
                  </div>
                </button>
              ))}
              <button className="new-card" onClick={() => setCreating(true)}>
                <span>
                  <Plus size={24} />
                </span>
                <b>Start a new story</b>
                <small>A trip, a weekend, or everyday life</small>
              </button>
            </div>
          </section>
        ) : !snapshot ? (
          <div className="empty">
            <LoaderCircle className="spin" />
            Loading project…
          </div>
        ) : (
          <section className="workspace">
            <div className="page-heading">
              <div>
                <button
                  className="back"
                  onClick={() => {
                    setSelected(null);
                    setSnapshot(null);
                  }}
                >
                  <ArrowLeft size={14} /> All projects
                </button>
                <h1>{snapshot.title}</h1>
                <p className="muted">
                  {snapshot.brief || "It all starts with your footage."}
                </p>
              </div>
              <button
                className="primary"
                disabled={!!busy}
                onClick={() => uploadInput.current?.click()}
              >
                <Upload size={17} /> Add videos
              </button>
            </div>
            <input
              type="file"
              hidden
              multiple
              accept="video/*,.mts,.m2ts,.mov"
              ref={uploadInput}
              onChange={(e) => {
                if (e.target.files) upload(e.target.files);
                e.target.value = "";
              }}
            />
            {device && !config.ai_available && (
              <div className="notice" role="alert">
                Open AI models → On this PC to set up Whisper and Qwen.
              </div>
            )}
            {!local && !device && !config.ai_available && (
              <div className="notice">
                <Sparkles size={18} />
                <div>
                  <b>
                    {config.config_error
                      ? "Could not load AI configuration"
                      : config.planning_available || config.analysis_available
                        ? "Some AI roles need configuration"
                        : "AI is not connected yet"}
                  </b>
                  <span>
                    Local montage and manual cuts are available. Configure
                    providers to use chat and analysis.
                  </span>
                </div>
              </div>
            )}
            <div className="tabs">
              <button
                className={tab === "edit" ? "chosen" : ""}
                onClick={() => setTab("edit")}
              >
                <Film size={16} />
                Timeline
              </button>
              <button
                className={tab === "stories" ? "chosen" : ""}
                onClick={() => setTab("stories")}
              >
                <Film size={16} />
                Stories <span>{snapshot.stories.length}</span>
              </button>
              <button
                className={tab === "sources" ? "chosen" : ""}
                onClick={() => setTab("sources")}
              >
                <FolderOpen size={16} />
                Sources <span>{snapshot.assets.length}</span>
              </button>
              <button
                className={tab === "metrics" ? "chosen" : ""}
                onClick={() => setTab("metrics")}
              >
                <BarChart3 size={16} />
                Quality and agents
              </button>
            </div>
            {activeJobs.length > 0 && (
              <div className="job-strip">
                {activeJobs.map((j) => (
                  <div key={j.id}>
                    <LoaderCircle className="spin" size={15} />
                    <JobProgress
                      key={j.id + j.attempt + j.status}
                      job={j}
                      title={operations[j.kind] || j.kind}
                    />
                    <button
                      onClick={() =>
                        execute("Cancelling…", async () => {
                          await api(
                            `/projects/${selected}/jobs/${j.id}/cancel`,
                            { method: "POST" },
                          );
                          await refresh();
                        })
                      }
                    >
                      Cancel
                    </button>
                  </div>
                ))}
              </div>
            )}
            {snapshot.jobs.at(-1)?.status === "failed" && (
              <div role="alert" className="error retry-montage">
                <span>
                  {snapshot.jobs.at(-1)?.error?.type === "S3UploadFailedError"
                    ? "The last edit could not save media to storage. Your imported videos are still here."
                    : snapshot.jobs.at(-1)?.error?.message}{" "}
                  {snapshot.renders.length > 0 &&
                    "Previous exports are still available."}
                </span>
                {repeat && (
                  <button
                    className="secondary"
                    disabled={!!busy || !!activeJobs.length}
                    onClick={retryMontage}
                  >
                    Retry montage · {repeat.style} ·{" "}
                    {durationLabel(repeat.target_seconds)} ·{" "}
                    {repeat.model?.toUpperCase()}
                  </button>
                )}
              </div>
            )}
            <div hidden={tab !== "edit"}>
              <Timeline
                key={snapshot.id}
                data={snapshot}
                active={tab === "edit"}
                busy={!!busy || !!activeJobs.length}
                limit={config.max_output_seconds}
                maxClips={config.max_clips}
                ai={config.planning_available}
                device={device && config.ai_available}
                cloudDrafts={cloudDrafts || config.edit_mode === "cloud_ai"}
                route={route}
                openModels={() => {
                  setTab("edit");
                  openModels();
                }}
                largeModel={config.qwen_4b}
                xlModel={config.qwen_8b}
                audioAI={config.audio_ai}
                shelf={{
                  librarySize: config.collection_size,
                  genres: config.collection_genres,
                  visualAI: config.visual_ai,
                  songs: config.saved_songs ?? [],
                  importSongs: async () => {
                    const ids: string[] = [];
                    await execute("Importing saved music…", async () => {
                      try {
                        for (const song of config.saved_songs) {
                          const audio = await api<Asset>(
                            `/projects/${snapshot.id}/saved-music`,
                            {
                              method: "POST",
                              body: JSON.stringify({
                                sha256: song.sha256,
                                rights_confirmed: true,
                              }),
                            },
                          );
                          ids.push(audio.id);
                        }
                      } finally {
                        await refresh();
                      }
                    });
                    return ids.length === config.saved_songs.length ? ids : [];
                  },
                }}
                automate={(body) =>
                  execute("Preparing montage…", async () => {
                    await api(`/projects/${snapshot.id}/messages`, {
                      method: "POST",
                      body: JSON.stringify(body),
                    });
                    await refresh();
                  })
                }
                pick={() => uploadInput.current?.click()}
                drop={upload}
                submit={async (body) => {
                  await execute("Preparing cut…", async () => {
                    await api(`/projects/${snapshot.id}/cuts`, {
                      method: "POST",
                      body: JSON.stringify(body),
                    });
                    await refresh();
                  });
                }}
                music={(genre) => {
                  setSuggestedGenre(genre || "");
                  setShowMusic(true);
                  setLicenseNote("");
                  setTab("sources");
                }}
              />
            </div>
            {tab === "edit" ? null : tab === "metrics" ? (
              <>
                <div className="sources">
                  <h2>AI team</h2>
                  <p className="muted">
                    Current models by role. A configured key does not confirm
                    API availability.
                  </p>
                  <div className="job-table">
                    {Object.entries(config.routes).map(([role, route]) => (
                      <div key={role}>
                        <b>{aiRoles[role] || role}</b>
                        <span>
                          {route.provider} · {route.model}
                          {route.fallbacks?.map((backup, index) => (
                            <small
                              className="muted"
                              key={`${backup.provider}/${backup.model}`}
                            >
                              <br />
                              Backup {index + 1}: {backup.provider} ·{" "}
                              {backup.model}
                              {backup.configured ? "" : " · key required"}
                            </small>
                          ))}
                        </span>
                        <span className="badge">
                          {route.configured ? "Configured" : "Key required"}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
                <Metrics data={snapshot} />
              </>
            ) : tab === "sources" ? (
              <div className="sources">
                <div className="section-heading">
                  <h2>Source materials</h2>
                  <div className="row">
                    <button
                      className="secondary"
                      disabled={
                        !config.analysis_available || !!activeJobs.length
                      }
                      onClick={() =>
                        execute("Starting analysis…", async () => {
                          await api(`/projects/${selected}/analyze`, {
                            method: "POST",
                          });
                          await refresh();
                        })
                      }
                    >
                      Analyze
                    </button>
                    <button
                      className="secondary"
                      disabled={
                        !config.embedding_available ||
                        !!activeJobs.length ||
                        !!busy
                      }
                      title="Rebuild embeddings after changing the search model"
                      onClick={() =>
                        execute("Updating search…", async () => {
                          await api(
                            `/projects/${selected}/embeddings/reindex`,
                            { method: "POST" },
                          );
                          await refresh();
                        })
                      }
                    >
                      Rebuild search
                    </button>
                    <button
                      className="secondary"
                      onClick={() => {
                        setShowMusic(!showMusic);
                        setLicenseNote("");
                      }}
                    >
                      Add music
                    </button>
                  </div>
                </div>
                {device && (
                  <p className="muted">
                    Use Auto montage in Timeline. Whisper and Qwen run
                    automatically during editing.
                  </p>
                )}
                {config.analysis_mode === "sampled_frames" && (
                  <p className="muted">
                    Analysis uses sampled frames without speech recognition.
                    Brief events may be missed.
                  </p>
                )}
                {showMusic && (
                  <MusicSearch
                    key={selected}
                    genre={suggestedGenre}
                    onConfirm={setLicenseNote}
                  />
                )}
                {showMusic && (
                  <div className="music-form">
                    <label>
                      Source and usage rights
                      <input
                        value={licenseNote}
                        onChange={(e) => setLicenseNote(e.target.value)}
                        placeholder="For example: my own track, I hold all rights"
                      />
                    </label>
                    <button
                      className="primary"
                      disabled={!licenseNote.trim() || !!busy}
                      onClick={() => musicInput.current?.click()}
                    >
                      Choose audio
                    </button>
                    <input
                      hidden
                      ref={musicInput}
                      type="file"
                      accept="audio/*"
                      onChange={(e) => {
                        if (e.target.files) upload(e.target.files, true);
                        e.target.value = "";
                      }}
                    />
                  </div>
                )}
                {snapshot.assets.length ? (
                  snapshot.assets.map((a) => (
                    <div className="asset-row" key={a.id}>
                      <span className="file-icon">
                        <Film size={20} />
                      </span>
                      <div>
                        <b>{a.original_name}</b>
                        <small>
                          {a.kind === "audio" ? "Music library" : "Video"} ·{" "}
                          {seconds(a.duration_us)}
                        </small>
                      </div>
                      <span className={`badge ${a.status}`}>
                        {(local || device) && a.status === "imported"
                          ? "Available"
                          : labels[a.status]}
                      </span>
                    </div>
                  ))
                ) : (
                  <EmptyUpload onClick={() => uploadInput.current?.click()} />
                )}
              </div>
            ) : (
              <div className="story-layout">
                <div className="story-area">
                  {story ? (
                    <>
                      <button
                        className="back"
                        onClick={() => {
                          setStoryId(null);
                          setVersionId(null);
                        }}
                      >
                        <ArrowLeft size={14} /> All stories
                      </button>
                      <h2>{story.title}</h2>
                      <div className="player">
                        {render ? (
                          <video
                            controls
                            key={render.id}
                            src={`/api/projects/${selected}/objects/${render.storage_object_id}`}
                          />
                        ) : (
                          <div className="empty">
                            <Film size={40} />
                            <p>Your video will appear after rendering</p>
                          </div>
                        )}
                      </div>
                      <div className="version-bar">
                        <label>
                          Version
                          <select
                            aria-label="Story version"
                            value={playingVersion || ""}
                            onChange={(e) => setVersionId(e.target.value)}
                          >
                            {versions.map((v) => (
                              <option value={v.id} key={v.id}>
                                {v.revision}
                                {v.id === story.current_version_id
                                  ? " · current"
                                  : ""}
                              </option>
                            ))}
                          </select>
                        </label>
                        {render && (
                          <a
                            className="secondary"
                            download
                            href={`/api/projects/${selected}/objects/${render.storage_object_id}`}
                          >
                            <ArrowDownToLine size={16} />
                            Download
                          </a>
                        )}
                      </div>
                      <p className="muted">{story.description}</p>
                      {versionId && versionId !== story.current_version_id && (
                        <p className="notice">
                          You are viewing an earlier version. New edits apply to
                          the current version.
                        </p>
                      )}
                    </>
                  ) : snapshot.stories.length ? (
                    <div className="stories-grid">
                      {snapshot.stories.map((s, i) => (
                        <button
                          className="story-card"
                          key={s.id}
                          onClick={() => {
                            setStoryId(s.id);
                            setVersionId(null);
                          }}
                        >
                          <div className={`card-cover cover-${i % 3}`}>
                            <Film size={35} />
                            <span className="badge">{labels[s.status]}</span>
                          </div>
                          <div className="card-body">
                            <h3>{s.title}</h3>
                            <p>{s.description}</p>
                            <span className="watch">
                              Open story <ChevronRight size={15} />
                            </span>
                          </div>
                        </button>
                      ))}
                    </div>
                  ) : (
                    <div
                      className="start-story"
                      onDragOver={(e) => e.preventDefault()}
                      onDrop={(e) => {
                        e.preventDefault();
                        if (!busy) upload(e.dataTransfer.files);
                      }}
                    >
                      <EmptyUpload
                        onClick={() => uploadInput.current?.click()}
                      />
                      <p className="muted">
                        {snapshot.assets.length
                          ? `${snapshot.assets.length} sources uploaded. ${device ? "Open Auto montage in Timeline." : local ? "Use Timeline to create a cut." : "Describe your idea in chat."}`
                          : `Up to ${config.max_upload_mb} MB and ${config.max_asset_seconds / 60} minutes per video`}
                      </p>
                    </div>
                  )}
                </div>
                <aside className="chat">
                  <header>
                    <span className="agent-symbol">
                      <Sparkles size={19} />
                    </span>
                    <div>
                      <b>
                        {story ? "Developing your story" : "Project director"}
                      </b>
                      <small>
                        {config.planning_available
                          ? "Story · music · editing"
                          : device
                            ? "Whisper + Qwen in Auto montage"
                            : local
                              ? "Chat is off in Local edit"
                              : "Waiting for AI connection"}
                      </small>
                    </div>
                    <MessageCircle size={17} />
                  </header>
                  <div className="chat-messages">
                    {messages.length ? (
                      messages.map((m) => (
                        <div className={`message ${m.role}`} key={m.id}>
                          <small>{m.role === "user" ? "You" : "VMerger"}</small>
                          <p>{m.text}</p>
                        </div>
                      ))
                    ) : device ? (
                      <div className="chat-welcome">
                        <Sparkles size={28} />
                        <h3>Choose moments on this PC</h3>
                        <p>
                          Use Director’s notes in Auto montage to describe the
                          conversations or reactions you want to keep.
                        </p>
                        <button
                          onClick={() => {
                            const panel =
                              document.querySelector<HTMLDetailsElement>(
                                ".auto-cut",
                              );
                            if (panel) {
                              panel.open = true;
                              panel.scrollIntoView({ block: "start" });
                            }
                          }}
                        >
                          Open Auto montage <ArrowUp size={14} />
                        </button>
                      </div>
                    ) : (
                      <div className="chat-welcome">
                        <Sparkles size={28} />
                        <h3>What story shall we tell?</h3>
                        <p>
                          Describe the mood, length and moments you want to
                          keep.
                        </p>
                        <button
                          disabled={!config.planning_available}
                          onClick={() =>
                            setPrompt("Create a short, warm story of this trip")
                          }
                        >
                          A warm travel story <ArrowUp size={14} />
                        </button>
                        <button
                          disabled={!config.planning_available}
                          onClick={() =>
                            setPrompt(
                              "Split the events into several short stories",
                            )
                          }
                        >
                          Several separate stories <ArrowUp size={14} />
                        </button>
                      </div>
                    )}
                  </div>
                  {!device && (
                    <form
                      className="composer"
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (prompt.trim()) send(prompt);
                      }}
                    >
                      <textarea
                        aria-label="Video request"
                        value={prompt}
                        onChange={(e) => setPrompt(e.target.value)}
                        placeholder="Describe an idea or ask for a change…"
                        disabled={!config.planning_available}
                        maxLength={4000}
                      />
                      <footer>
                        <small>
                          {activeJobs.length
                            ? "Working on your previous request"
                            : "Edit through conversation"}
                        </small>
                        <button
                          aria-label="Send"
                          className="send"
                          disabled={
                            !config.planning_available ||
                            !prompt.trim() ||
                            !!busy ||
                            !!activeJobs.length
                          }
                        >
                          <ArrowUp size={18} />
                        </button>
                      </footer>
                    </form>
                  )}
                </aside>
              </div>
            )}
          </section>
        )}
      </main>
      {creating && (
        <div className="modal-backdrop">
          <form
            className="modal"
            onSubmit={(e) => {
              e.preventDefault();
              execute("Creating…", async () => {
                const p = await api<Project>("/projects", {
                  method: "POST",
                  body: JSON.stringify({ title, brief }),
                });
                await refreshList();
                setCreating(false);
                setTitle("");
                setBrief("");
                openProject(p.id);
                setFirstVideos([]);
                if (firstVideos.length) {
                  await importFiles(p.id, firstVideos);
                }
              });
            }}
          >
            <div className="row">
              <h2>Your next story starts here</h2>
              <button
                type="button"
                className="icon-button"
                aria-label="Close"
                disabled={!!busy}
                onClick={() => {
                  setFirstVideos([]);
                  setCreating(false);
                }}
              >
                <X size={20} />
              </button>
            </div>
            <label>
              Project title
              <input
                autoFocus
                required
                maxLength={140}
                placeholder="For example, a weekend by the sea"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </label>
            <label>
              What is your footage about?
              <textarea
                maxLength={4000}
                placeholder={
                  device
                    ? "Optional. Set the pace and mood in Auto montage."
                    : local
                      ? "Optional notes about this project."
                      : "Optional. You can tell us later in chat."
                }
                value={brief}
                onChange={(e) => setBrief(e.target.value)}
              />
            </label>
            {(device || local) && (
              <div>
                <input
                  ref={projectFiles}
                  type="file"
                  multiple
                  hidden
                  accept="video/*,.mts,.m2ts,.mkv"
                  aria-label="Project videos"
                  onChange={(event) => {
                    setFirstVideos(Array.from(event.target.files ?? []));
                    event.target.value = "";
                  }}
                />
                <div className="row">
                  <button
                    className="secondary"
                    type="button"
                    disabled={!!busy}
                    onClick={() => projectFiles.current?.click()}
                  >
                    <Upload size={16} />{" "}
                    {firstVideos.length
                      ? `${firstVideos.length} selected`
                      : "Choose videos"}
                  </button>
                  {firstVideos.length > 0 ? (
                    <button
                      type="button"
                      disabled={!!busy}
                      onClick={() => setFirstVideos([])}
                    >
                      Clear
                    </button>
                  ) : (
                    <small>Optional · import from this PC</small>
                  )}
                </div>
              </div>
            )}
            <small className="file-limits">
              Up to {config.max_project_assets} files per project ·{" "}
              {config.max_upload_mb} MiB and{" "}
              {durationLabel(config.max_asset_seconds)} per file ·{" "}
              {durationLabel(config.max_output_seconds)} per export
            </small>
            <button className="primary" disabled={!title.trim() || !!busy}>
              Create project <ChevronRight size={18} />
            </button>
          </form>
        </div>
      )}
    </div>
  );
}

function ProjectCover({
  project,
  enabled,
}: {
  project: Project;
  enabled: boolean;
}) {
  const [unavailable, setUnavailable] = useState(false);
  const [missingImage, setMissingImage] = useState(false);
  if (!enabled) return <Film size={36} />;
  if (!project.cover_id || unavailable) {
    if (!project.camera_id || missingImage) return <Film size={36} />;
    return (
      <img
        alt=""
        loading="lazy"
        src={`/api/projects/${project.id}/poster/${project.camera_id}`}
        onError={() => setMissingImage(true)}
      />
    );
  }
  return (
    <video
      aria-hidden="true"
      muted
      playsInline
      preload="metadata"
      onError={() => setUnavailable(true)}
      src={`/api/projects/${project.id}/objects/${project.cover_id}#t=0.25`}
    />
  );
}

function RecentProject({
  project,
  open,
}: {
  project: Project;
  open: (id: string) => void;
}) {
  return (
    <section className="recent-project" key={project.id}>
      <div className="recent-image">
        <ProjectCover project={project} enabled />
      </div>
      <div className="recent-info">
        <p className="eyebrow">
          {project.last_job_status === "failed"
            ? "RESUME PROJECT"
            : "RECENT PROJECT"}
        </p>
        <h2>{project.title}</h2>
        <p>
          {project.video_count
            ? `${project.video_count} videos · ${durationLabel((project.footage_us ?? 0) / 1e6)} of footage`
            : "Ready for your first clip"}
        </p>
        <button className="primary" onClick={() => open(project.id)}>
          Continue editing <ChevronRight size={16} />
        </button>
      </div>
    </section>
  );
}

function EmptyUpload({ onClick }: { onClick: () => void }) {
  return (
    <button className="upload-zone" onClick={onClick}>
      <span className="upload-symbol">
        <Upload size={27} />
      </span>
      <h2>Add the moments of your story</h2>
      <p>Drop videos here or choose files</p>
      <span className="secondary">
        Choose videos <Plus size={16} />
      </span>
    </button>
  );
}

function Metrics({ data }: { data: Snapshot }) {
  const plan = summarize(data.eval_results, "plan_valid");
  const decode = summarize(data.eval_results, "decode_pass");
  const times = data.ai_calls
    .filter((c) => c.duration_ms !== null)
    .map((c) => c.duration_ms! / 1000);
  const failed = data.jobs.filter((j) => j.status === "failed");
  const series = data.eval_results
    .filter((r) => r.metric === "duration_error_seconds")
    .map((r, i) => ({ run: i + 1, seconds: r.value, time: r.created_at }));
  const latency = data.ai_calls
    .filter((c) => c.duration_ms !== null)
    .map((c, i) => ({
      call: i + 1,
      seconds: c.duration_ms! / 1000,
      role: c.purpose,
      status: c.status,
    }));
  return (
    <div className="metrics">
      <div className="section-heading">
        <div>
          <h2>Measured results</h2>
          <p className="muted">
            Actual observations for this project. N counts measurements, not
            independent projects.
          </p>
        </div>
        <span className="badge">{data.eval_results.length} observations</span>
      </div>
      <div className="metric-grid">
        <Metric
          name="Plan validity"
          value={
            plan.value === null ? "—" : `${(plan.value * 100).toFixed(0)}%`
          }
          note={`N=${plan.n} · rules and source bounds`}
        />
        <Metric
          name="Full decoding"
          value={
            decode.value === null ? "—" : `${(decode.value * 100).toFixed(0)}%`
          }
          note={`N=${decode.n} · output file verification`}
        />
        <Metric
          name="AI latency, p95"
          value={
            percentile(times, 0.95) === null
              ? "—"
              : `${percentile(times, 0.95)!.toFixed(1)} s`
          }
          note={`N=${times.length} · calls, including failures`}
        />
        <Metric
          name="Cost"
          value="—"
          note="Pricing unverified · not counted as zero"
        />
      </div>
      <div className="chart-grid">
        <div className="chart-card">
          <h3>Agent call latency</h3>
          <p>Seconds · per call</p>
          {latency.length ? (
            <ResponsiveContainer width="100%" height={230}>
              <LineChart data={latency}>
                <CartesianGrid vertical={false} strokeDasharray="3 3" />
                <XAxis dataKey="call" />
                <YAxis />
                <Tooltip />
                <Line
                  type="linear"
                  dataKey="seconds"
                  name="Seconds"
                  stroke="#3e8c70"
                  strokeWidth={2}
                  dot
                />
              </LineChart>
            </ResponsiveContainer>
          ) : (
            <div className="chart-empty">
              No calls yet.
              <br />
              The chart appears after agents run.
            </div>
          )}
        </div>
        <div className="chart-card">
          <h3>Render duration error</h3>
          <p>|Actual − planned| · seconds</p>
          {series.length ? (
            <ResponsiveContainer width="100%" height={230}>
              <LineChart data={series}>
                <CartesianGrid vertical={false} strokeDasharray="3 3" />
                <XAxis dataKey="run" />
                <YAxis />
                <Tooltip />
                <Line
                  type="linear"
                  dataKey="seconds"
                  name="Error, s"
                  stroke="#b98a45"
                  strokeWidth={2}
                  dot
                />
              </LineChart>
            </ResponsiveContainer>
          ) : (
            <div className="chart-empty">
              No renders yet.
              <br />
              FFmpeg measurements will appear here.
            </div>
          )}
        </div>
      </div>
      <div className="quality-note">
        <Check size={19} />
        <div>
          <b>Technical checks and creative quality are measured separately</b>
          <p>
            A valid plan does not establish film quality. Storytelling, music
            fit and review accuracy need labeled examples and human ratings. No
            results or confidence intervals are available yet.
          </p>
        </div>
      </div>
      <h3>Processing history</h3>
      {data.jobs.length ? (
        <div className="job-table">
          {data.jobs.map((j) => (
            <div key={j.id}>
              <b>{operations[j.kind] || j.kind}</b>
              <span>Attempt {j.attempt}</span>
              <span className={`badge ${j.status}`}>{labels[j.status]}</span>
              {j.error && <small>{j.error.type}</small>}
            </div>
          ))}
        </div>
      ) : (
        <p className="muted">Processing has not started yet.</p>
      )}
      {failed.length > 0 && (
        <p className="error">
          Failed jobs: {failed.length}. They remain in the history and are
          included in statistics.
        </p>
      )}
    </div>
  );
}
function Metric({
  name,
  value,
  note,
}: {
  name: string;
  value: string;
  note: string;
}) {
  return (
    <div className="metric-card">
      <span>{name}</span>
      <strong>{value}</strong>
      <small>{note}</small>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>{isReturn ? <SignInResult /> : <App />}</React.StrictMode>,
);
