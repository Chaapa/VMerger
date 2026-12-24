import { useEffect, useState } from "react";
import { Cloud, LoaderCircle, Settings2 } from "lucide-react";
import { api, durationLabel } from "./api";
import type { Asset, Clip } from "./types";
import { ManageUsage } from "./ModelHub";
import {
  providers,
  destination,
  describe,
  type CloudRoute,
} from "./modelRoutes";
import "./cloud.css";

type Draft = { clips: Clip[]; seconds: number };

type Props = {
  project: string;
  route: CloudRoute;
  openModels: () => void;
  videos: Asset[];
  limit: number;
  disabled: boolean;
  onApply: (clips: Clip[]) => void;
};

export function CloudDraft({
  project,
  route,
  openModels,
  videos,
  limit,
  disabled,
  onApply,
}: Props) {
  const { model, choice, method, profile } = route;
  const { provider, account, saved, name } = destination(choice, method);
  const vision = providers[choice].frames;
  const [notes, setNotes] = useState("");
  const [seconds, setSeconds] = useState(Math.min(30, limit));
  const [frames, setFrames] = useState(false);
  const [filenames, setFilenames] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [excluded, setExcluded] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [proposal, setProposal] = useState<Draft | null>(null);
  const [error, setError] = useState("");
  const selection = videos.filter((v) => !excluded.includes(v.id));
  const sourceIds = selection.map((v) => v.id).join(",");
  useEffect(() => {
    setConfirmed(false);
    setProposal(null);
    setError("");
  }, [
    sourceIds,
    provider,
    account,
    model,
    frames,
    filenames,
    notes,
    seconds,
    profile,
    choice,
    route,
  ]);

  const propose = async () => {
    if (!confirmed || busy || disabled) return;
    setError("");
    setBusy(true);
    setProposal(null);
    setConfirmed(false);
    try {
      const result = await api<Draft>("/projects/" + project + "/cloud-draft", {
        method: "POST",
        body: JSON.stringify({
          provider,
          model: model.trim(),
          profile,
          saved,
          account,
          sources: selection.map((v) => v.id),
          notes,
          seconds,
          frames,
          filenames,
          confirmed: true,
        }),
      });
      setProposal(result);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const count = selection.length;
  return (
    <details className="cloud-draft" open>
      <summary>
        <Cloud size={18} /> Cloud drafts{" "}
        <span>
          {describe(route)} · {model}
        </span>
      </summary>
      <div className="draft-connection">
        <button
          type="button"
          className="secondary"
          disabled={busy}
          onClick={openModels}
        >
          <Settings2 size={16} />
          Change model
        </button>
        {provider === "chatgpt" && (
          <span>
            Using ChatGPT plan · <ManageUsage />
          </span>
        )}
      </div>
      <fieldset disabled={disabled || busy}>
        <div className="draft-heading">
          <label>
            Max seconds
            <input
              type="number"
              min={1}
              max={limit}
              value={seconds || ""}
              onChange={(e) => setSeconds(Number(e.target.value))}
            />
          </label>
          <small>
            Suggest up to 64 shots. Review the draft before replacing your
            timeline.
          </small>
        </div>
        <details className="draft-sources">
          <summary>
            Source selection · {count} of {videos.length}
          </summary>
          <div>
            <button type="button" onClick={() => setExcluded([])}>
              All
            </button>{" "}
            ·{" "}
            <button
              type="button"
              onClick={() => setExcluded(videos.map((v) => v.id))}
            >
              None
            </button>
          </div>
          {videos.map((v) => (
            <label key={v.id}>
              <input
                type="checkbox"
                checked={!excluded.includes(v.id)}
                onChange={(e) =>
                  setExcluded(
                    e.target.checked
                      ? excluded.filter((x) => x !== v.id)
                      : [...excluded, v.id],
                  )
                }
              />
              {selection.indexOf(v) >= 0 ? selection.indexOf(v) + 1 + ". " : ""}
              {v.original_name} ·{" "}
              {durationLabel(Math.floor(v.duration_us / 1e6))}
            </label>
          ))}
        </details>
        <label>
          Editing instructions
          <textarea
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            maxLength={2500}
            rows={2}
            placeholder="Start with a wide view from source 1. End on the sunset in source 4."
          />
        </label>
        <div className="draft-options">
          {vision && (
            <label>
              <input
                type="checkbox"
                checked={frames}
                onChange={(e) => setFrames(e.target.checked)}
              />{" "}
              Include two frames per video
            </label>
          )}
          <label>
            <input
              type="checkbox"
              checked={filenames}
              onChange={(e) => setFilenames(e.target.checked)}
            />{" "}
            Include file names
          </label>
        </div>
        {(!count || count > 24) && (
          <small role="alert">Select between 1 and 24 videos.</small>
        )}
        {(!Number.isInteger(seconds) || seconds > limit || seconds < 1) && (
          <small role="alert">Choose 1 to {limit} whole seconds.</small>
        )}
        {!frames && (
          <small>
            Text only. Refer to the source numbers above in your instructions.
          </small>
        )}
        <label className="draft-consent">
          <input
            type="checkbox"
            checked={confirmed}
            onChange={(e) => setConfirmed(e.target.checked)}
          />
          Send my instructions, target length and {count} source durations
          {frames ? " plus " + count * 2 + " JPEGs" : ""}
          {filenames ? " and file names" : ""} to {name}
          {provider === "openrouter" || provider === "perplexity"
            ? " and its model provider"
            : ""}
          . Charges may apply. Audio stays local.
        </label>
        <button
          type="button"
          className="primary"
          disabled={
            !confirmed ||
            !count ||
            count > 24 ||
            !notes.trim() ||
            !model.trim() ||
            seconds < 1 ||
            seconds > limit ||
            !Number.isInteger(seconds)
          }
          onClick={propose}
        >
          {busy ? (
            <>
              <LoaderCircle size={16} className="spin" /> Preparing draft…
            </>
          ) : (
            "Suggest a cut"
          )}
        </button>
        {proposal && (
          <div className="draft-review">
            <strong>
              {proposal.clips.length} shots · {proposal.seconds.toFixed(1)}{" "}
              seconds
            </strong>
            <ol>
              {proposal.clips.map((c, i) => (
                <li key={i}>
                  {videos.find((v) => v.id === c.asset_id)?.original_name} ·{" "}
                  {c.start.toFixed(1)}–{c.end.toFixed(1)} s
                </li>
              ))}
            </ol>
            <button
              type="button"
              className="primary"
              onClick={() => {
                onApply(proposal.clips);
                setProposal(null);
              }}
            >
              Use on timeline
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() => setProposal(null)}
            >
              Discard
            </button>
            <small>
              Review the timeline, then choose Create cut to save a version.
            </small>
          </div>
        )}
      </fieldset>
      {error && provider === "chatgpt" && <ManageUsage />}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {disabled && (
        <small>
          Finish your current edit and unlock the opening to request another
          draft.
        </small>
      )}
    </details>
  );
}
