import { describe, expect, it } from "vitest";
import { previewRanges, segmentTimes, shotChoices } from "./sequence";
import type { Asset, Clip } from "./types";

const clips: Clip[] = [
  { asset_id: "a", start: 7, end: 14, effect: "warm" },
  { asset_id: "b", start: 24, end: 24.5, effect: "none" },
  { asset_id: "c", start: 4, end: 10, effect: "fade", chapter: "B" },
];

describe("single-shot changes", () => {
  const videos: Asset[] = ["a", "b", "c", "d"].map((id) => ({
    id,
    kind: "video",
    storage_object_id: id,
    original_name: id,
    status: "ready",
    duration_us: 25000000,
    metadata: { has_audio: true, license_confirmed: false },
  }));
  it("uses free footage of equal length and respects locks, titles and privacy", () => {
    const scene = {
      ...clips[1],
      cutaways: [{ asset_id: "d", start: 0, offset: 0, seconds: 0.5 }],
    };
    const draft = [clips[0], scene, { ...clips[2], speech_warning: true }];
    expect(shotChoices(draft, 0, videos, 1, true)).toEqual([]);
    expect(shotChoices(draft, 2, videos, 0, true)).toEqual([]);
    expect(
      shotChoices([{ ...clips[0], card: "City" }], 0, videos, 0, true),
    ).toEqual([]);
    const picks = shotChoices(draft, 0, videos, 0, true);
    expect(picks.map((x) => x.video.id)).toEqual(["b", "d", "a"]);
    const { next } = picks[1];
    expect(next.start).toBeGreaterThanOrEqual(0.5);
    expect(next.end - next.start).toEqual(7);
    expect(next.effect).toBe("warm");
    expect(clips[0].asset_id).toBe("a");
  });
  it("keeps the original speech and never erases an existing insert", () => {
    const scene: Clip = { ...clips[0], focus: "dialogue" };
    expect(shotChoices([scene], 0, videos, 0, false)).toEqual([]);
    const { next } = shotChoices([scene], 0, videos, 0, true)[0];
    expect(next).toMatchObject(scene);
    expect(next.cutaways?.[0]).toMatchObject({
      asset_id: "b",
      seconds: 3.5,
      offset: 1.75,
    });
    expect(shotChoices([next], 0, videos, 0, true)).toEqual([]);
  });
  it("offers no replacement if there is no continuous free range", () => {
    const full = { ...clips[0], start: 5, end: 19 };
    expect(shotChoices([full], 0, [videos[0]], 0, true)).toEqual([]);
  });
});

describe("draft timing previews", () => {
  it("uses the last three seconds before the join, preserving very short shots", () => {
    expect(previewRanges(clips, 1)).toEqual([
      { ...clips[0], start: 11 },
      clips[1],
    ]);
    expect(previewRanges(clips, 2)).toEqual([
      clips[1],
      { asset_id: "c", start: 4, end: 7, effect: "fade" },
    ]);
  });
  it("shows a trimmed opening without modifying the original", () => {
    expect(previewRanges(clips, 0)).toEqual([{ ...clips[0], end: 10 }]);
    expect(clips[0].end).toEqual(14);
    expect(previewRanges([], 0)).toEqual([]);
  });
  it("places cuts on film time, independent of source offsets", () => {
    expect(segmentTimes(clips).map((x) => x.start)).toEqual([0, 7, 7.5]);
  });
});
