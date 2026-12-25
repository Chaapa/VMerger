import { useEffect, useRef, useState } from "react";
import {
  ChevronDown,
  Clapperboard,
  Users,
  Zap,
  Mountain,
  Mic,
  Music2,
  Heart,
  Film,
} from "lucide-react";
import type { Asset, Montage, Story, MusicShelf } from "./types";

const styles = [
  {
    id: "friends",
    name: "Friends on tour",
    icon: Users,
    seconds: 900,
    note: "Conversations and reactions between scenic breaks.",
  },
  {
    id: "highlights",
    name: "Highlights",
    icon: Zap,
    seconds: 180,
    note: "Short reactions, movement and cuts on the beat.",
  },
  {
    id: "cinematic",
    name: "Cinematic",
    icon: Mountain,
    seconds: 480,
    note: "Longer views, warmer colour and room for ambience.",
  },
  {
    id: "vlog",
    name: "Vlog",
    icon: Mic,
    seconds: 600,
    note: "Follow the narrator and keep full replies.",
  },
  {
    id: "party",
    name: "Party",
    icon: Music2,
    seconds: 180,
    note: "Short cuts, fast movement and music up front.",
  },
  {
    id: "memories",
    name: "Memories",
    icon: Heart,
    seconds: 480,
    note: "Quiet reactions, warmer colours and longer shots.",
  },
  {
    id: "extended",
    name: "Director’s cut",
    icon: Film,
    seconds: 900,
    note: "More time for conversation and side stories.",
  },
] as const;

const genres = [
  "korean",
  "hip hop",
  "trap",
  "lofi",
  "cinematic",
  "jazz",
  "electronic",
  "house",
  "acoustic",
  "rap",
  "funk",
  "ambient",
  "piano",
  "rock",
  "pop",
  "classical",
];
function savedGenre(extra: string[] = []) {
  try {
    const saved = localStorage.getItem("vmerger.musicGenre") || "";
    return [...genres, ...extra].includes(saved) ? saved : "";
  } catch {
    return "";
  }
}

type Props = {
  story?: Story;
  previous?: Montage | null;
  previouslyScored?: boolean;
  videos: Asset[];
  audio: Asset[];
  disabled: boolean;
  ai: boolean;
  device?: boolean;
  largeModel?: boolean;
  xlModel?: boolean;
  audioAI?: boolean;
  shelf: MusicShelf;
  limit: number;
  music: (genre?: string) => void;
  automate: (body: object) => Promise<void>;
};

export function AutoMontage({
  story,
  previous,
  previouslyScored,
  videos,
  audio,
  disabled,
  ai,
  device = false,
  largeModel = false,
  xlModel = false,
  audioAI = false,
  shelf,
  limit,
  music,
  automate,
}: Props) {
  const [style, setStyle] = useState<Montage["style"]>(
    previous?.style ?? "friends",
  );
  const [seconds, setSeconds] = useState(
    Math.min(previous?.target_seconds ?? 900, limit),
  );
  const [tracks, setTracks] = useState<string[] | null>(
    previouslyScored && device ? null : (previous?.tracks ?? null),
  );
  const [musicStyle, setMusicStyle] = useState(() =>
    previous ? (previous.music_style ?? "") : savedGenre(shelf.genres),
  );
  const [credits, setCredits] = useState(
    previouslyScored && device ? "" : (previous?.credits ?? ""),
  );
  const [review, setReview] = useState(false);
  const importedCredits = (tracks ?? [])
    .map((id) => audio.find((a) => a.id === id)?.metadata.public_credit)
    .filter(Boolean)
    .join(" • ");
  const [hd, setHD] = useState(previous?.full_hd ?? true);
  const [phone, setPhone] = useState(previous?.phone_copy ?? true);
  const [useAI, setAI] = useState(device);
  useEffect(() => setAI(device), [device]);
  const [model, setModel] = useState(
    xlModel && previous?.model === "8b"
      ? "8b"
      : largeModel && (previous?.model === "4b" || !previous?.model)
        ? "4b"
        : "2b",
  );
  const [critic, setCritic] = useState(previous?.review ?? true);
  const [reuse, setReuse] = useState(previous?.reuse_analysis ?? false);
  const [cleanVoice, setCleanVoice] = useState(
    previous ? !!previous.clean_voice : device && audioAI,
  );
  const [fullReview, setFullReview] = useState(
    previous ? !!previous.full_review : true,
  );
  const [extras, setExtras] = useState(previous?.outtakes ?? device);
  const [cutStyle, setCutStyle] = useState<NonNullable<Montage["cut_style"]>>(
    previous?.cut_style ?? (previous ? "off" : "auto"),
  );
  const [collection, setCollection] = useState(
    previous?.use_collection ?? !previous,
  );
  const useCollection = !!shelf.librarySize && collection;
  const [structure, setStructure] = useState<
    NonNullable<Montage["story_mode"]>
  >(previous?.story_mode ?? "story");
  const [cards, setCards] = useState<NonNullable<Montage["title_style"]>>(
    previous?.title_style ?? "atlas",
  );
  const [stabilize, setStabilize] = useState(previous?.stabilize ?? false);
  const autoScore = device && useAI && tracks === null;
  const searchGenre =
    musicStyle ||
    {
      friends: "korean",
      highlights: "trap",
      cinematic: "cinematic",
      vlog: "lofi",
      party: "house",
      memories: "acoustic",
      extended: "hip hop",
    }[style];
  const [brief, setBrief] = useState("");
  const pending = useRef(false);
  const ready = device || videos.every((v) => v.status === "ready");
  const custom = !!tracks?.length;
  const total = videos.reduce((n, v) => n + v.duration_us / 1e6, 0);
  const start = async () => {
    if (pending.current) return;
    pending.current = true;
    try {
      await automate({
        story_id: story?.id ?? null,
        context_version_id: story?.current_version_id ?? null,
        text:
          (useAI && brief.trim()) ||
          `Make a ${style} montage up to ${seconds} seconds.`,
        request_id: crypto.randomUUID(),
        local_montage: !useAI,
        ...(useAI && device ? { on_device: true } : {}),
        montage: {
          style,
          target_seconds: seconds,
          tracks,
          ...(autoScore && musicStyle ? { music_style: musicStyle } : {}),
          ...(device && useAI
            ? {
                model,
                review: critic,
                ...(reuse ? { reuse_analysis: true } : {}),
                full_review: critic && fullReview,
                story_mode: critic ? structure : "classic",
                title_style: cards,
                cut_style: critic && structure !== "classic" ? cutStyle : "off",
                use_collection: autoScore && useCollection,
                outtakes: critic && extras,
              }
            : {}),
          clean_voice: cleanVoice,
          stabilize,
          full_hd: hd,
          phone_copy: phone,
          credits:
            tracks?.length === 0 ||
            (!audio.length && !(autoScore && useCollection))
              ? ""
              : credits.trim() || importedCredits,
        },
      });
    } finally {
      pending.current = false;
    }
  };
  return (
    <details className="auto-cut" open={device || undefined}>
      <summary>
        <Clapperboard size={19} />
        Auto montage
        <span>
          {styles.find((s) => s.id === style)?.name} · up to{" "}
          {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}
        </span>
        <ChevronDown size={17} />
      </summary>
      <div className="auto-body">
        <div className="presets" role="group" aria-label="Editing style">
          {styles.map((s) => (
            <button
              key={s.id}
              aria-pressed={style === s.id}
              aria-description={s.note}
              onClick={() => {
                setStyle(s.id);
                setSeconds(Math.min(limit, s.seconds));
              }}
            >
              <s.icon size={18} />
              <b>{s.name}</b>
              <small>{s.note}</small>
            </button>
          ))}
        </div>
        <small className="selected-preset" aria-live="polite">
          {styles.find((s) => s.id === style)?.note}
        </small>
        <div className="auto-fields">
          <label>
            Target seconds
            <input
              type="number"
              min={1}
              max={limit}
              step={1}
              value={seconds || ""}
              onChange={(e) => setSeconds(Number(e.target.value))}
            />
            {(!Number.isInteger(seconds) || seconds < 1 || seconds > limit) && (
              <small role="alert">
                Use a whole number between 1 and {limit} seconds.
              </small>
            )}
          </label>
          <label>
            Soundtrack
            <select
              value={tracks === null ? "auto" : custom ? "choose" : "none"}
              onChange={(e) => {
                setCredits("");
                setTracks(
                  e.target.value === "auto"
                    ? null
                    : e.target.value === "none"
                      ? []
                      : [audio[0].id],
                );
              }}
            >
              <option value="auto">
                {device && useAI
                  ? "Auto · match chapters"
                  : "Auto · licensed tracks"}
              </option>
              <option value="none">Original sound only</option>
              {!!audio.length && (
                <option value="choose">Choose playlist</option>
              )}
            </select>
          </label>
          {autoScore && (
            <label>
              Music style
              <select
                value={musicStyle}
                onChange={(e) => {
                  setMusicStyle(e.target.value);
                  try {
                    localStorage.setItem("vmerger.musicGenre", e.target.value);
                  } catch {
                    /* Session only */
                  }
                }}
              >
                <option value="">From director’s notes</option>
                <option value="korean">Korean hip-hop</option>
                <option value="hip hop">Hip-hop</option>
                <option value="trap">Trap</option>
                <option value="lofi">Lo-fi</option>
                <option value="cinematic">Cinematic</option>
                <option value="jazz">Jazz</option>
                <option value="electronic">Electronic</option>
                {[
                  ...genres.slice(7),
                  ...(shelf.genres ?? []).filter((g) => !genres.includes(g)),
                ].map((g) => (
                  <option key={g} value={g}>
                    {g[0].toUpperCase() + g.slice(1)}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label>
            Export
            <select
              value={hd ? "hd" : "small"}
              onChange={(e) => setHD(e.target.value === "hd")}
            >
              <option value="hd">1080p · 50 fps</option>
              <option value="small">720p · 30 fps</option>
            </select>
          </label>
          <label className="auto-check">
            <input
              type="checkbox"
              checked={phone}
              onChange={(e) => setPhone(e.target.checked)}
            />
            Phone copy · 480p
          </label>
        </div>
        {autoScore && !!shelf.librarySize && (
          <div className="collection-note">
            <label className="auto-check">
              <input
                type="checkbox"
                checked={collection}
                onChange={(e) => setCollection(e.target.checked)}
              />
              Local collection · {shelf.librarySize} tracks ·{" "}
              {shelf.genres?.length} genres
            </label>
            <small>
              {collection
                ? "Rotate music across finished films. Only the chosen tracks are added to this project. Include the artist credits when sharing."
                : "Choose among songs already in this project."}
            </small>
          </div>
        )}
        {autoScore && (
          <div className="auto-hint">
            {audio.length || useCollection
              ? "Matches licensed tracks to each chapter and looks for energetic passages between conversations. Choose playlist to keep a fixed order."
              : "Import licensed tracks or use a saved mix to add music."}
            {!!audio.length && (
              <button onClick={() => music(searchGenre)}>
                Find more music
              </button>
            )}
          </div>
        )}
        {!!shelf.songs.length && tracks?.length !== 0 && (
          <div className="auto-hint">
            <button onClick={() => setReview(!review)} aria-expanded={review}>
              Saved mix · {shelf.songs.length} tracks
            </button>
            {review && (
              <div className="saved-mix">
                {shelf.songs.map((song) => (
                  <small key={song.sha256}>{song.credit}</small>
                ))}
                <button
                  disabled={disabled}
                  onClick={async () => {
                    const ids = await shelf.importSongs();
                    if (ids.length) {
                      setTracks(autoScore ? null : ids);
                      setCredits("");
                      setReview(false);
                    }
                  }}
                >
                  {autoScore
                    ? "I checked the rights · add to Auto"
                    : "I checked the rights · use saved mix"}
                </button>
              </div>
            )}
          </div>
        )}
        {custom && (
          <div className="auto-songs">
            <small>
              Choose up to six tracks in playback order. Longer films change
              tracks every two chapters.
            </small>
            {audio.map((a) => {
              const i = tracks!.indexOf(a.id);
              return (
                <button
                  key={a.id}
                  aria-pressed={i >= 0}
                  disabled={i < 0 && tracks!.length >= 6}
                  onClick={() => {
                    setCredits("");
                    setTracks(
                      i < 0
                        ? [...tracks!, a.id]
                        : tracks!.filter((k) => k !== a.id),
                    );
                  }}
                >
                  {i >= 0 && i + 1 + " · "}
                  {a.original_name}
                </button>
              );
            })}
          </div>
        )}
        {tracks?.length !== 0 &&
          (audio.length || (autoScore && useCollection) ? (
            <label>
              Public music credits{" "}
              <small>
                Included in both files. Private rights notes stay in the
                project.
              </small>
              <input
                maxLength={3000}
                placeholder="Artist, track, source, licence and edits"
                value={credits || importedCredits}
                onChange={(e) => setCredits(e.target.value)}
              />
            </label>
          ) : (
            <div className="auto-hint">
              Only camera audio is available.{" "}
              <button
                onClick={() => music(autoScore ? searchGenre : undefined)}
              >
                Find licensed music
              </button>
            </div>
          ))}
        {(ai || device) && (
          <label className="auto-check">
            <input
              type="checkbox"
              checked={useAI}
              onChange={(e) => setAI(e.target.checked)}
            />
            {device
              ? "Whisper + Qwen · Russian speech and video on this PC"
              : "Use AI scene analysis and available transcripts"}
          </label>
        )}
        {device && useAI && (
          <div className="studio-settings">
            <label>
              Local model
              <select value={model} onChange={(e) => setModel(e.target.value)}>
                <option value="2b">Qwen 2B</option>
                <option value="4b" disabled={!largeModel}>
                  Qwen 4B
                </option>
                <option value="8b" disabled={!xlModel}>
                  Qwen 8B · slower
                </option>
              </select>
            </label>
            <div className="studio-review">
              <label className="auto-check">
                <input
                  type="checkbox"
                  checked={reuse}
                  onChange={(e) => setReuse(e.target.checked)}
                />
                Reuse analysis in memory
              </label>
              <small>
                Keeps transcripts and scene choices in this worker’s RAM. Stop
                the app or run the next Whisper + Qwen montage with this option
                off to clear them. Media is still decoded on each run.
              </small>
              <label className="auto-check">
                <input
                  type="checkbox"
                  checked={critic}
                  onChange={(e) => setCritic(e.target.checked)}
                />
                Director and critic
              </label>
              <small>
                Check replies, replace shaky views and listen back to the mix.
                Quote a line in your notes to prioritise it.
              </small>
              {!largeModel && (
                <small>
                  For Qwen 4B, run Install local AI 4B.cmd and refresh.
                </small>
              )}
              {!xlModel && (
                <small>Optional model · Install local AI 8B.cmd</small>
              )}
              {critic && (
                <>
                  <label>
                    Story structure
                    <select
                      value={structure}
                      onChange={(e) =>
                        setStructure(e.target.value as typeof structure)
                      }
                    >
                      <option value="story">
                        Story · teaser and callbacks
                      </option>
                      <option value="linear">Travel diary · in order</option>
                      <option value="classic">Studio 3 · original tools</option>
                    </select>
                  </label>
                  {structure !== "classic" && (
                    <>
                      <label>
                        Editing rhythm
                        <select
                          value={cutStyle}
                          onChange={(e) =>
                            setCutStyle(e.target.value as typeof cutStyle)
                          }
                        >
                          <option value="auto">Director’s choice</option>
                          <option value="pulse">Pulse · build momentum</option>
                          <option value="observe">
                            Observe · linger on details
                          </option>
                          <option value="playful">
                            Playful · comic timing
                          </option>
                          <option value="off">
                            Studio 4 · original rhythm
                          </option>
                        </select>
                      </label>
                      {cutStyle !== "off" && (
                        <small>
                          {shelf.visualAI
                            ? "DINOv2 compares images. "
                            : "Motion matching active. Install visual AI.cmd adds DINOv2. "}
                          Qwen considers alternate cuts, sound bridges and
                          pauses in the score.
                        </small>
                      )}
                      <label>
                        On-screen titles
                        <select
                          value={cards}
                          onChange={(e) =>
                            setCards(e.target.value as typeof cards)
                          }
                        >
                          <option value="atlas">
                            Atlas · route and chapters
                          </option>
                          <option value="quiet">Minimal · names only</option>
                          <option value="off">Off</option>
                        </select>
                      </label>
                      <small>
                        Plan the whole trip first. Check the finished film for
                        weak shots and possible private details. Review flagged
                        frames before sharing.
                      </small>
                    </>
                  )}
                  <label className="auto-check">
                    <input
                      type="checkbox"
                      checked={fullReview}
                      onChange={(e) => setFullReview(e.target.checked)}
                    />
                    Check every dialogue · slower
                  </label>
                  <small>
                    {fullReview && audioAI
                      ? "Check voices, reactions and song vocals. Compare noise reduction against the original."
                      : fullReview
                        ? "Install audio AI.cmd for DeepFilterNet, vocal and speaker analysis."
                        : "Check a sample of the mix with Whisper."}
                  </small>
                  {fullReview &&
                    structure !== "classic" &&
                    cutStyle !== "off" && (
                      <small>
                        Look for unused footage to cover a blocked lens or show
                        a related detail during long dialogue. Review the
                        inserts in Editing choices. Restore REC brings back the
                        original view.
                      </small>
                    )}
                  <label className="auto-check">
                    <input
                      type="checkbox"
                      checked={extras}
                      onChange={(e) => setExtras(e.target.checked)}
                    />
                    Make a separate outtakes reel
                  </label>
                  <small>
                    Up to 3 minutes of unused footage, with original sound.
                    Available under Story to edit.
                  </small>
                </>
              )}
            </div>
          </div>
        )}
        {useAI && (
          <label>
            Director’s notes
            <input
              maxLength={device ? 400 : 4000}
              placeholder={
                device
                  ? "Keep the funny dialogue and my friends’ reactions"
                  : "Keep the whole joke and the reaction afterwards"
              }
              value={brief}
              onChange={(e) => setBrief(e.target.value)}
            />
          </label>
        )}
        <div className="auto-fields studio-finish">
          <label className="auto-check">
            <input
              type="checkbox"
              checked={cleanVoice}
              onChange={(e) => setCleanVoice(e.target.checked)}
            />
            {device && useAI && audioAI && fullReview && critic
              ? "Reduce dialogue noise · DeepFilterNet"
              : "Reduce dialogue noise"}
          </label>
          <label className="auto-check">
            <input
              type="checkbox"
              checked={stabilize}
              onChange={(e) => setStabilize(e.target.checked)}
            />
            Stabilise video · slower
          </label>
        </div>
        <div className="auto-end">
          <small>
            {!videos.length
              ? "Import videos to begin."
              : useAI && !ready
                ? "Run analysis in Sources first."
                : `${videos.length} videos · ${Math.round(total)} s in import order. ${useAI ? (device ? "Speech and frame analysis starts automatically. No API key needed." : "AI uses your configured providers.") : "Local selection uses motion and sound levels."} Short trips stay short.`}
            {story && " Rebuilds from all sources as a new version."}
          </small>
          <button
            className="primary"
            onClick={start}
            disabled={
              disabled ||
              !videos.length ||
              seconds < 1 ||
              seconds > limit ||
              !Number.isInteger(seconds) ||
              (useAI && !ready)
            }
          >
            <Clapperboard size={16} />
            Make montage
          </button>
        </div>
      </div>
    </details>
  );
}
