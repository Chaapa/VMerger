import { useEffect, useRef, useState } from "react";
import {
  ArrowDownToLine,
  ArrowDown,
  ArrowUp,
  Film,
  LockKeyhole,
  Plus,
  Play,
  Trash2,
  VolumeX,
} from "lucide-react";
import type { Asset, Clip, Snapshot, Story, MusicShelf } from "./types";
import { AutoMontage } from "./AutoMontage";
import { CloudDraft } from "./CloudDraft";
import type { CloudRoute } from "./modelRoutes";
import { ClipStrip } from "./ClipStrip";
import { ShotSwap } from "./ShotSwap";
import { durationLabel } from "./api";
import "./timeline.css";

type Props = {
  data: Snapshot;
  busy: boolean;
  active: boolean;
  limit: number;
  maxClips: number;
  ai: boolean;
  device?: boolean;
  cloudDrafts?: boolean;
  route: CloudRoute | null;
  openModels: () => void;
  largeModel?: boolean;
  xlModel?: boolean;
  audioAI?: boolean;
  shelf: MusicShelf;
  automate: (body: object) => Promise<void>;
  pick: () => void;
  drop: (files: FileList) => void;
  submit: (body: object) => Promise<void>;
  music: (genre?: string) => void;
};

const length = (clip: Clip) => clip.end - clip.start;
const duration = (asset: Asset) => asset.duration_us / 1e6;
const fromAsset = (a: Asset): Clip => ({
  asset_id: a.id,
  start: 0,
  end: duration(a),
  effect: "none",
});
const seconds = (value: number) => Number(value.toFixed(3)) + " s";
const clock = (value: number) =>
  Math.floor(value / 60) +
  ":" +
  String(Math.floor(value % 60)).padStart(2, "0");

export function Timeline(props: Props) {
  const [chosen, setChosen] = useState("");
  const stories = props.data.stories;
  const story = stories.find((s) => s.id === chosen) || stories[0];
  return (
    <>
      {stories.length > 1 && (
        <label>
          Story to edit
          <select value={story?.id} onChange={(e) => setChosen(e.target.value)}>
            {stories.map((s) => (
              <option key={s.id} value={s.id}>
                {s.title}
              </option>
            ))}
          </select>
        </label>
      )}
      <Editor {...props} key={story?.id || "new"} story={story} />
    </>
  );
}

function Editor({
  data,
  busy,
  active,
  limit,
  maxClips,
  ai,
  device,
  cloudDrafts,
  route,
  openModels,
  largeModel,
  xlModel,
  audioAI,
  shelf,
  automate,
  pick,
  drop,
  submit,
  music,
  story,
}: Props & { story?: Story }) {
  const videos = data.assets.filter((a) => a.kind === "video");
  const audio = data.assets.filter(
    (a) => a.kind === "audio" && a.metadata.license_confirmed,
  );
  const versions = data.edit_versions
    .filter((v) => v.story_id === story?.id)
    .sort((a, b) => a.revision - b.revision);
  const latest = versions.at(-1);
  const current = versions.find((v) => v.id === story?.current_version_id);
  const sample = data.settings.sample;
  const initial = () => {
    if (current || latest) return (current || latest)!.plan.clips;
    if (sample)
      return sample.slice(0, 3).map((id, i): Clip => ({
        asset_id: id,
        start: 0,
        end: i === 0 ? 2 : 3,
        effect: "none",
      }));
    return videos.map(fromAsset);
  };
  const [draft, setClips] = useState(initial);
  const [base, setBase] = useState(current?.id);
  const [track, setTrack] = useState(
    (current || latest)?.plan.music_asset_id || "",
  );
  const [locked, setLocked] = useState(false);
  const [lockSeconds, setLockSeconds] = useState("5");
  const [view, setView] = useState("");
  const [preview, setPreview] = useState("");
  const [dirty, setDirty] = useState(false);
  const [sent, setSent] = useState("");
  const seen = useRef(new Set(videos.map((a) => a.id)));
  const player = useRef<HTMLVideoElement>(null);
  const pendingSeek = useRef<number | null>(null);
  const retry = useRef({ key: "", id: "" });
  const display = versions.find((v) => v.id === view) || current;
  const historical = !!display && display.id !== current?.id;
  const clips = historical ? display.plan.clips : draft;
  const montage = (display || latest)?.plan.montage;
  const lockTarget = Number(lockSeconds);
  const chapters: {
    at: number;
    title: string;
    song?: string;
    change: boolean;
    offset?: number;
  }[] = [];
  let elapsed = 0;
  let song: string | undefined;
  const directed = display?.plan.clips.some((c) => !!c.cue);
  const cards: { at: number; title: string; kind: string }[] = [];
  for (const c of display?.plan.clips ?? []) {
    if (c.card)
      cards.push({ at: elapsed, title: c.card, kind: c.role || "title" });
    if (c.pause_score)
      cards.push({ at: elapsed, title: "Location sound", kind: "music pause" });
    if (c.edit)
      cards.push({
        at: elapsed,
        title:
          c.edit === "match"
            ? "Matched cut"
            : c.edit === "detail"
              ? "Closer view"
              : "Hold the view",
        kind: "picture",
      });
    for (const view of c.cutaways ?? []) {
      if (!view.bridge && !view.memory)
        cards.push({
          at: elapsed + view.offset,
          title: c.focus === "recording" ? "Covered dark scene" : "Cutaway",
          kind: seconds(view.seconds) + " · camera audio",
        });
      if (view.bridge)
        cards.push({
          at: elapsed + view.offset,
          title: view.bridge + "-cut",
          kind: "sound bridge",
        });
      if (view.memory)
        cards.push({
          at: elapsed + view.offset,
          title: "Earlier",
          kind: "callback",
        });
    }
    if (c.chapter) {
      const tracks = display?.plan.montage?.tracks;
      const index = c.cue
        ? c.cue - 1
        : directed
          ? null
          : tracks?.length
            ? Math.floor(chapters.length / 2) % tracks.length
            : null;
      if (index !== null)
        song = audio.find((a) => a.id === tracks?.[index])?.original_name;
      chapters.push({
        at: elapsed,
        title: c.chapter,
        song,
        change: !!c.cue,
        offset: c.music_start,
      });
    }
    elapsed += length(c);
  }
  const published = data.renders.filter(
    (r) => r.story_id === story?.id && r.status === "ready",
  );
  const render = published.find(
    (r) => r.version_id === display?.id && r.purpose !== "preview",
  );
  const phone = published.find(
    (r) => r.version_id === display?.id && r.purpose === "preview",
  );
  const url = (id: string) => `/api/projects/${data.id}/objects/${id}`;
  const source =
    videos.find((a) => a.id === preview) ||
    (!render ? videos.find((a) => a.id === clips[0]?.asset_id) : undefined);
  const picture = render?.profile.review;
  const seekFilm = (at: number) => {
    if (source || !player.current?.readyState) {
      pendingSeek.current = at;
      setPreview("");
    } else {
      player.current.currentTime = at;
    }
    player.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  };
  const object = source?.storage_object_id || render?.storage_object_id;
  const stale = base !== current?.id;
  const reset = () => {
    setClips(initial());
    setTrack((current || latest)?.plan.music_asset_id || "");
    setBase(current?.id);
    setLocked(false);
    setDirty(false);
    setSent("");
    setPreview("");
    setView("");
    retry.current.key = "";
  };
  useEffect(() => {
    if (stale && (!dirty || current?.source_message_id === sent)) reset();
  }, [current?.id, dirty, sent]);
  useEffect(() => {
    const fresh = videos.filter((a) => !seen.current.has(a.id));
    if (fresh.length && !story && !sample)
      setClips((old) => [...old, ...fresh.map(fromAsset)]);
    fresh.forEach((a) => seen.current.add(a.id));
  }, [data.assets]);
  useEffect(() => {
    if (!active) player.current?.pause();
  }, [active]);
  const total = clips.reduce((n, c) => n + length(c), 0);
  let fixed = 0,
    protectedTime = 0;
  if (locked && current && !historical) {
    for (const c of current.plan.clips) {
      if (protectedTime >= lockTarget - 1e-6) break;
      fixed++;
      protectedTime += length(c);
    }
  }
  const changedOpening =
    current &&
    current.plan.clips.some(
      (c, i, all) =>
        all.slice(0, i).reduce((n, k) => n + length(k), 0) <
          lockTarget - 1e-6 && JSON.stringify(c) !== JSON.stringify(clips[i]),
    );
  const invalid = clips.findIndex(
    (c) =>
      c.start < 0 ||
      length(c) < 0.25 ||
      c.end > duration(videos.find((v) => v.id === c.asset_id)!) + 0.001,
  );
  const problem = stale
    ? "A newer cut is ready. Load it to edit."
    : invalid >= 0
      ? `Clip ${invalid + 1} needs at least 0.25 s within the source.`
      : total > limit + 1e-7
        ? `This timeline runs ${durationLabel(Math.ceil(total))}. Export limit is ${durationLabel(limit)}. All sources are available. Choose Auto montage or trim the timeline.`
        : clips.length > maxClips
          ? `Use up to ${maxClips} clips.`
          : "";
  const change = (next: Clip[]) => {
    setDirty(true);
    setClips(next);
  };
  const update = (i: number, patch: Partial<Clip>) =>
    change(
      clips.map((c, j) => {
        if (i !== j) return c;
        const next = { ...c, ...patch };
        if ("start" in patch || "end" in patch || "asset_id" in patch) {
          delete next.cutaways;
          delete next.continuous;
          delete next.edit;
          delete next.pause_score;
        }
        if ("asset_id" in patch) {
          delete next.card;
          delete next.role;
          delete next.speech_warning;
        }
        return next;
      }),
    );
  const move = (i: number, delta: number) => {
    const next = [...clips];
    [next[i], next[i + delta]] = [next[i + delta], next[i]];
    change(next);
  };
  const create = async () => {
    const body = {
      story_id: story?.id || null,
      parent_version_id: base || null,
      protect_seconds: protectedTime,
      plan: {
        title: story?.title || data.title,
        summary: "Timeline edit",
        clips,
        music_asset_id: track || null,
        music_gain: current?.plan.music_gain ?? 0.12,
        montage,
        script: (current || latest)?.plan.script,
      },
    };
    const key = JSON.stringify(body);
    if (retry.current.key !== key)
      retry.current = { key, id: crypto.randomUUID() };
    setPreview("");
    setView("");
    await submit({ ...body, request_id: retry.current.id });
  };
  const lastJob = data.jobs.find(
    (j) => latest && j.input.version_id === latest.id,
  );
  const lastRequest = data.messages.find(
    (m) => m.id === latest?.source_message_id,
  )?.request_id;
  const failed = lastJob && ["failed", "cancelled"].includes(lastJob.status);
  useEffect(() => {
    if (latest && latest.source_message_id && lastRequest === retry.current.id)
      setSent(latest.source_message_id);
    if (failed && lastRequest === retry.current.id) retry.current.key = "";
  }, [latest?.id, lastJob?.status]);
  const readOnly = busy || stale || historical;
  const saved =
    display && (historical || (!busy && !failed && !dirty && !stale));
  const nextVersion = (latest?.revision || 0) + 1;
  let time = 0;
  return (
    <section
      className="cut"
      aria-label="Local editor"
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        if (!busy) drop(e.dataTransfer.files);
      }}
    >
      {route ? (
        <CloudDraft
          key={[
            current?.id || "new",
            route.choice,
            route.method,
            route.model,
            route.profile,
          ].join("|")}
          route={route}
          openModels={openModels}
          project={data.id}
          videos={videos}
          limit={limit}
          disabled={readOnly || dirty || locked}
          onApply={(selected) => {
            setView("");
            setPreview("");
            change(selected);
          }}
        />
      ) : (
        cloudDrafts && (
          <div className="draft-entry">
            <div>
              <h3>Cloud drafts</h3>
              <p className="muted">
                Choose a model to suggest a cut from your footage.
              </p>
            </div>
            <button className="secondary" onClick={openModels}>
              Choose model
            </button>
          </div>
        )
      )}
      <AutoMontage
        key={current?.id || "initial"}
        previous={montage}
        previouslyScored={(current || latest)?.plan.clips.some((c) => !!c.cue)}
        story={story}
        videos={videos}
        audio={audio}
        disabled={readOnly || dirty || locked}
        limit={limit}
        ai={ai}
        device={device}
        largeModel={largeModel}
        xlModel={xlModel}
        audioAI={audioAI}
        shelf={shelf}
        music={music}
        automate={async (body) => {
          setView("");
          setPreview("");
          await automate(body);
        }}
      />
      {!historical && (locked || dirty) && (
        <small>
          Save or reset timeline edits and unlock the opening to rebuild from
          all sources.
        </small>
      )}
      <div className="studio">
        <aside className="bin">
          <div className="cut-title">
            <b>Footage</b>
            <span>{videos.length}</span>
          </div>
          <div className="bin-list">
            {videos.map((a) => (
              <div
                key={a.id}
                className={
                  source?.id === a.id ? "bin-item selected" : "bin-item"
                }
              >
                <button
                  onClick={() => setPreview(a.id)}
                  title={a.original_name}
                >
                  <span className="thumb">
                    <video
                      src={url(a.storage_object_id) + "#t=0.1"}
                      muted
                      preload="metadata"
                    />
                    <Play size={13} />
                  </span>
                  <span>
                    <b>{a.original_name}</b>
                    <small>
                      {seconds(duration(a))}{" "}
                      {!a.metadata.has_audio && <VolumeX size={12} />}
                    </small>
                  </span>
                </button>
                <button
                  disabled={readOnly}
                  aria-label={"Append " + a.original_name}
                  title="Append to timeline"
                  onClick={() => change([...clips, fromAsset(a)])}
                >
                  <Plus size={16} />
                </button>
              </div>
            ))}
          </div>
          <button className="bin-add" disabled={busy} onClick={pick}>
            <Plus size={16} /> Import footage
          </button>
        </aside>
        <div className="monitor">
          <div className="cut-title">
            <b>
              {source
                ? "Source preview"
                : display
                  ? "Export preview"
                  : "Preview"}
            </b>
            <div className="versions">
              {versions
                .filter((v) => published.some((r) => r.version_id === v.id))
                .map((v) => (
                  <button
                    key={v.id}
                    aria-pressed={!source && v.id === display?.id}
                    onClick={() => {
                      setPreview("");
                      setView(v.id);
                    }}
                  >
                    V{v.revision}
                  </button>
                ))}
            </div>
          </div>
          <div className="screen">
            {object ? (
              <video
                aria-label="Preview"
                ref={player}
                onLoadedMetadata={(event) => {
                  if (!source && pendingSeek.current !== null) {
                    event.currentTarget.currentTime = pendingSeek.current;
                    pendingSeek.current = null;
                  }
                }}
                key={object}
                src={url(object)}
                controls
                playsInline
              />
            ) : (
              <button disabled={busy} onClick={pick}>
                <Film size={34} />
                Drop your videos here or choose files
              </button>
            )}
          </div>
          <div className="caption">
            <span>
              {source?.original_name ||
                display?.change_summary ||
                "Start with a video from your computer."}
            </span>
            {render && display && (
              <a
                className="download-cut"
                href={url(render.storage_object_id)}
                download={`VMerger-V${display.revision}.mp4`}
              >
                <ArrowDownToLine size={15} />
                Download V{display.revision}
              </a>
            )}
            {phone && display && (
              <a
                className="download-cut"
                href={url(phone.storage_object_id)}
                download={`VMerger-V${display.revision}-Phone.mp4`}
              >
                <ArrowDownToLine size={15} />
                Phone · 480p
              </a>
            )}
          </div>
        </div>
      </div>
      <div className="sequence">
        <div className="cut-title">
          <b>Timeline</b>
          {current && !historical && !locked && (
            <label className="lock-length">
              Opening (s)
              <input
                aria-label="Opening duration"
                type="number"
                step="0.1"
                min="0.1"
                max={limit}
                value={lockSeconds}
                disabled={readOnly}
                onChange={(e) => setLockSeconds(e.target.value)}
              />
            </label>
          )}
          {current && !historical && (
            <label className="lock">
              <input
                type="checkbox"
                checked={locked}
                disabled={
                  readOnly ||
                  (!locked &&
                    (lockTarget < 0.1 ||
                      lockTarget > limit ||
                      changedOpening ||
                      track !== (current.plan.music_asset_id || "")))
                }
                onChange={(e) => setLocked(e.target.checked)}
              />
              <LockKeyhole size={14} />
              {locked
                ? `Protected · ${seconds(protectedTime)}`
                : `Lock first ${lockTarget} seconds`}
            </label>
          )}
          <span className="cut-info">
            {seconds(total)} · V
            {saved
              ? display.revision
              : busy && latest
                ? latest.revision
                : nextVersion}{" "}
            {saved
              ? "· Saved"
              : busy
                ? "· Processing"
                : failed
                  ? "· Retry"
                  : "· Draft"}
          </span>
          <button
            className="primary"
            disabled={readOnly || !clips.length || !!problem}
            onClick={create}
          >
            <Film size={16} />
            Create cut
          </button>
        </div>
        <ClipStrip
          key={display?.id ?? "new"}
          clips={clips}
          project={data.id}
          frozen={fixed}
          draft={!historical && (dirty || !render)}
          disabled={busy || invalid >= 0 || stale || !active}
          seek={seekFilm}
        />
        {current && !readOnly && !problem && (
          <ShotSwap
            key={`swap-${current.id}`}
            videos={videos}
            clips={clips}
            frozen={fixed}
            montage={!!montage}
            change={change}
          />
        )}
        {historical && (
          <p className="cut-note">
            Viewing V{display?.revision}. Select V{current?.revision} to
            continue editing.
          </p>
        )}
        {montage && (
          <p className="cut-note">{(display || latest)?.plan.summary}</p>
        )}
        {picture && (
          <section className="film-review">
            <b>Final review · {picture.repairs.length} picture fixes</b>
            <small>
              {picture.frames
                ? "One sampled frame per second. Review possible private details before sharing."
                : "Visual privacy review unavailable. Check the picture before sharing."}
            </small>
            {picture.warnings.length > 0 && (
              <strong>
                Review before sharing · check personal details and requests to
                stop filming
              </strong>
            )}
            <div>
              {picture.warnings.map((x) => (
                <button
                  type="button"
                  className="risk"
                  onClick={() => seekFilm(x.at)}
                  key={x.at + x.kind}
                >
                  <time>{clock(x.at)}</time> · {x.kind}
                </button>
              ))}
            </div>
            {!!picture.listen?.length && (
              <>
                <small>
                  Listen back · Whisper heard different words in the mix
                </small>
                <div>
                  {picture.listen.map((at) => (
                    <button type="button" onClick={() => seekFilm(at)} key={at}>
                      {clock(at)} · dialogue
                    </button>
                  ))}
                </div>
              </>
            )}
            {!!picture.check.length && <small>Check the picture</small>}
            <div>
              {picture.check.map((x) => (
                <button
                  type="button"
                  onClick={() => seekFilm(x.at)}
                  key={x.at + x.kind}
                >
                  {clock(x.at)} · {x.kind}
                </button>
              ))}
            </div>
          </section>
        )}
        {!!display?.plan.script?.length && (
          <details className="chapter-list">
            <summary>
              Director’s outline · {display.plan.script.length} scenes
            </summary>
            <ol className="story-outline">
              {display.plan.script.map((act, i) => (
                <li key={i}>
                  <b>{act.heading}</b> · {act.purpose} · {act.mood}
                  {act.cast ? " · speaker mention " + act.cast : ""}
                  {act.teaser ? " · teaser candidate" : ""}
                </li>
              ))}
            </ol>
          </details>
        )}
        {render && cards.length > 0 && (
          <details className="chapter-list">
            <summary>
              Titles and callbacks · Editing choices · {cards.length}
            </summary>
            <div>
              {cards.map((x) => (
                <button
                  type="button"
                  key={x.at + x.kind}
                  onClick={() => seekFilm(x.at)}
                >
                  <time>{clock(x.at)}</time>
                  <span>{x.title}</span>
                  <small>{x.kind}</small>
                </button>
              ))}
            </div>
          </details>
        )}
        {render && chapters.length > 0 && (
          <details className="chapter-list">
            <summary>
              Chapters and music · V{display?.revision} · {chapters.length}
            </summary>
            <div>
              {chapters.map(({ at, title, song, change, offset }) => (
                <button key={at} type="button" onClick={() => seekFilm(at)}>
                  <time>{clock(at)}</time>
                  <span>{title}</span>
                  <small>
                    {change && "♫ "}
                    {song || "Location sound"}
                    {offset ? " · from " + clock(offset) : ""}
                  </small>
                </button>
              ))}
            </div>
          </details>
        )}
        {sample && !montage && (
          <p className="cut-note">
            {!current
              ? "Create the eight-second cut. Green has no audio."
              : current.revision === 1
                ? "Lock the opening. In clip 3, choose D - yellow.mp4 and create another cut."
                : "Select V1 and V2 above the preview to compare the last three seconds."}
          </p>
        )}
        {!historical && problem && (
          <p className="error" role="alert">
            {problem}
          </p>
        )}
        {!clips.length && (
          <p className="cut-note">
            Add clips with the + button beside each source.
          </p>
        )}
        {clips.map((c, i) => {
          const start = time;
          time += length(c);
          const frozen = i < fixed;
          return (
            <fieldset
              key={i}
              className="clip-row"
              disabled={readOnly || frozen}
            >
              <div className="clip-index">
                <b>
                  {frozen ? (
                    <LockKeyhole size={14} />
                  ) : (
                    String(i + 1).padStart(2, "0")
                  )}
                </b>
                <small>
                  {start.toFixed(1)}–{time.toFixed(1)} s
                </small>
              </div>
              <label>
                Source
                <select
                  aria-label={`Clip ${i + 1} source`}
                  value={c.asset_id}
                  onChange={(e) => {
                    const a = videos.find((v) => v.id === e.target.value)!;
                    update(i, {
                      ...fromAsset(a),
                      end: Math.min(duration(a), length(c)),
                      effect: c.effect,
                    });
                  }}
                >
                  {videos.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.original_name}
                    </option>
                  ))}
                </select>
              </label>
              {(["start", "end"] as const).map((field) => (
                <label key={field}>
                  {field === "start" ? "In (s)" : "Out (s)"}
                  <input
                    aria-label={`Clip ${i + 1} ${field}`}
                    type="number"
                    step="0.05"
                    min="0"
                    value={c[field]}
                    onChange={(e) =>
                      update(i, { [field]: Number(e.target.value) })
                    }
                  />
                </label>
              ))}
              <label>
                Effect
                <select
                  aria-label={`Clip ${i + 1} effect`}
                  value={c.effect}
                  onChange={(e) =>
                    update(i, { effect: e.target.value as Clip["effect"] })
                  }
                >
                  {["none", "warm", "monochrome", "fade", "night"].map((x) => (
                    <option key={x} value={x}>
                      {x[0].toUpperCase() + x.slice(1)}
                    </option>
                  ))}
                </select>
              </label>
              <div className="clip-buttons">
                {c.pause_score && (
                  <button
                    type="button"
                    disabled={i < fixed}
                    onClick={() => update(i, { pause_score: false })}
                  >
                    Restore music
                  </button>
                )}
                {c.edit === "detail" && (
                  <button
                    type="button"
                    disabled={i < fixed}
                    onClick={() => update(i, { edit: "" })}
                  >
                    Restore framing
                  </button>
                )}
                {c.card && (
                  <button
                    type="button"
                    disabled={i < fixed}
                    onClick={() => update(i, { card: "" })}
                  >
                    Remove title · {c.card}
                  </button>
                )}
                {c.focus === "recording" && !!c.cutaways?.length && (
                  <button
                    disabled={i < fixed}
                    title="Remove all overlays on this recording and restore the original picture with its audio waveform."
                    onClick={() => update(i, { cutaways: [] })}
                  >
                    Restore REC
                  </button>
                )}
                {c.focus !== "recording" &&
                  c.cutaways?.map((view, index) => (
                    <button
                      key={view.offset}
                      disabled={i < fixed}
                      title={`Silent insert at +${view.offset.toFixed(1)} s. Click to restore the original picture.`}
                      onClick={() =>
                        update(i, {
                          cutaways: c.cutaways?.filter((_, j) => j !== index),
                        })
                      }
                    >
                      Remove {view.bridge ? view.bridge + "-cut" : "insert"} · +
                      {view.offset.toFixed(1)} s
                    </button>
                  ))}
                <button
                  aria-label={`Move clip ${i + 1} up`}
                  disabled={i <= fixed}
                  onClick={() => move(i, -1)}
                >
                  <ArrowUp size={15} />
                </button>
                <button
                  aria-label={`Move clip ${i + 1} down`}
                  disabled={i === clips.length - 1}
                  onClick={() => move(i, 1)}
                >
                  <ArrowDown size={15} />
                </button>
                <button
                  aria-label={`Remove clip ${i + 1}`}
                  onClick={() => change(clips.filter((_, idx) => idx !== i))}
                >
                  <Trash2 size={15} />
                </button>
              </div>
            </fieldset>
          );
        })}
        <footer>
          {montage ? (
            <span>
              {montage.tracks?.length
                ? "Playlist · " +
                  montage.tracks
                    .map((id) => audio.find((a) => a.id === id)?.original_name)
                    .join(" / ")
                : "Original sound only"}
            </span>
          ) : audio.length ? (
            <label>
              Music
              <select
                value={historical ? display.plan.music_asset_id || "" : track}
                disabled={locked || readOnly}
                onChange={(e) => {
                  setDirty(true);
                  setTrack(e.target.value);
                }}
              >
                <option value="">Original sound only</option>
                {audio.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.original_name}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <button onClick={() => music()}>+ Add licensed music</button>
          )}
          {!historical && (dirty || stale) && (
            <button onClick={reset} disabled={busy}>
              {stale ? "Load current cut" : "Reset edits"}
            </button>
          )}
        </footer>
      </div>
    </section>
  );
}
