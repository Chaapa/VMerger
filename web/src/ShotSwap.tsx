import { useState } from "react";
import { ArrowLeftRight, Undo2 } from "lucide-react";
import { shotChoices, segmentTimes } from "./sequence";
import type { Asset, Clip } from "./types";

type Props = {
  clips: Clip[];
  videos: Asset[];
  frozen: number;
  montage: boolean;
  change: (next: Clip[]) => void;
};

export function ShotSwap({ clips, videos, frozen, montage, change }: Props) {
  const [picked, setPicked] = useState(-1);
  const [source, setSource] = useState("");
  const [undo, setUndo] = useState<{
    before: Clip[];
    after: Clip[];
    label: string;
  }>();
  const index = Math.max(frozen, Math.min(picked, clips.length - 1));
  if (!clips[index]) return null;
  const times = segmentTimes(clips);
  const choices = shotChoices(clips, index, videos, frozen, montage);
  const target = choices.find((x) => x.video.id === source) ?? choices[0];
  const canUndo = undo && clips === undo.after;
  return (
    <section className="swap" aria-label="Replace a shot">
      <div className="swap-controls">
        <label>
          Shot
          <select
            aria-label="Shot to change"
            value={index}
            onChange={(e) => {
              setPicked(Number(e.target.value));
              setSource("");
            }}
          >
            {times.map(({ start, seconds }, i) => (
              <option key={i} value={i} disabled={i < frozen}>
                {i + 1} · {start.toFixed(1)}–{(start + seconds).toFixed(1)} s
              </option>
            ))}
          </select>
        </label>
        {target && (
          <>
            <label>
              Unused footage
              <select
                aria-label="Unused footage"
                value={target.video.id}
                onChange={(e) => setSource(e.target.value)}
              >
                {choices.map(({ video, start }) => (
                  <option key={video.id} value={video.id}>
                    {video.original_name} · {start.toFixed(1)} s
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              className="secondary"
              onClick={() => {
                const after = clips.map((c, i) =>
                  i === index ? target.next : c,
                );
                setUndo({
                  before: clips,
                  after,
                  label: `Shot ${index + 1} · ${target.video.original_name}`,
                });
                change(after);
                setSource("");
              }}
            >
              <ArrowLeftRight size={15} />
              {target.spoken ? "Add cutaway" : "Swap shot"}
            </button>
          </>
        )}
        {canUndo && (
          <button
            type="button"
            className="secondary"
            onClick={() => {
              change(undo.before);
              setUndo(undefined);
            }}
          >
            <Undo2 size={15} />
            Undo swap
          </button>
        )}
      </div>
      <small role="status">
        {canUndo
          ? `${undo.label} added to draft. Preview the change and create a cut to save it.`
          : target
            ? target.spoken
              ? `Show a ${target.seconds.toFixed(1)} s insert over the original dialogue.`
              : "Replace picture and sound. Keep the timing and all other shots."
            : "No replacement available. Choose another shot or edit the clip below."}
      </small>
    </section>
  );
}
