import { useEffect, useRef, useState } from "react";
import { readResponse, statusMessage } from "./api";
import { Play, X } from "lucide-react";
import { previewRanges, segmentTimes } from "./sequence";
import type { Clip } from "./types";

type Props = {
  clips: Clip[];
  project: string;
  frozen: number;
  draft: boolean;
  disabled: boolean;
  seek: (time: number) => void;
};

export function ClipStrip({
  clips,
  project,
  frozen,
  draft,
  disabled,
  seek,
}: Props) {
  const [picked, setPicked] = useState<number | null>(null);
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  const ranges = segmentTimes(clips);
  const fingerprint = JSON.stringify([project, draft, clips, disabled]);

  function close() {
    active.current?.abort();
    active.current = null;
    setPicked(null);
    setUrl("");
    setError("");
  }
  useEffect(() => {
    close();
    return () => active.current?.abort();
  }, [fingerprint]);
  useEffect(
    () => () => {
      if (url) URL.revokeObjectURL(url);
    },
    [url],
  );

  async function choose(index: number) {
    if (!draft) return seek(ranges[index].start);
    close();
    const request = new AbortController();
    active.current = request;
    setPicked(index);
    try {
      const response = await fetch(`/api/projects/${project}/cut-preview`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-VMerger-Request": "1",
        },
        body: JSON.stringify({ clips: previewRanges(clips, index) }),
        signal: request.signal,
      });
      if (!response.ok) await readResponse(response);
      if (!response.headers.get("content-type")?.startsWith("video/"))
        throw new Error(statusMessage(response.status));
      const blob = await response.blob();
      if (!request.signal.aborted) setUrl(URL.createObjectURL(blob));
    } catch (e) {
      if (!request.signal.aborted)
        setError(e instanceof Error ? e.message : "Preview unavailable");
    }
  }
  if (!clips.length) return null;
  const waiting = picked !== null && !url && !error;
  return (
    <section className="clip-strip" aria-label="Cut points">
      <div className="strip-caption">
        <Play size={14} />
        {draft
          ? "Choose a clip to preview the cut into it"
          : "Choose a clip to jump to it in the export"}
        <span>
          {clips.length} {clips.length === 1 ? "clip" : "clips"}
        </span>
      </div>
      <div className="strip-scroll">
        <div className="strip-track" style={{ minWidth: 42 * clips.length }}>
          {ranges.map(({ start, seconds }, i) => (
            <button
              type="button"
              key={i}
              style={{ flexGrow: seconds }}
              title={`Clip ${i + 1} · ${start.toFixed(2)} s · ${seconds.toFixed(2)} s`}
              aria-label={`${draft ? "Preview" : "Seek to"} clip ${i + 1}`}
              className={i < frozen ? "protected" : clips[i].focus || "natural"}
              disabled={draft && (waiting || disabled)}
              aria-pressed={picked === i}
              onClick={() => choose(i)}
            >
              {i + 1}
            </button>
          ))}
        </div>
      </div>
      {picked !== null && (
        <div className="join-preview">
          <div className="strip-caption">
            <b>{picked ? `Cut ${picked} → ${picked + 1}` : "Opening"}</b>
            <span>Timing and camera audio only · up to 3 s per side</span>
            <button type="button" onClick={close} aria-label="Close preview">
              <X size={16} />
            </button>
          </div>
          {waiting && <small role="status">Rendering preview…</small>}
          {error && <small role="alert">{error}</small>}
          {url && (
            <video aria-label="Cut preview" controls playsInline src={url} />
          )}
        </div>
      )}
    </section>
  );
}
