import type { Asset, Clip } from "./types";

// Keep even sub-frame positions exact when the original plan used a fractional start.
const us = (seconds: number) => Math.round(seconds * 1e6);

export function shotChoices(
  clips: Clip[],
  index: number,
  videos: Asset[],
  frozen: number,
  montage: boolean,
) {
  const c = clips[index];
  if (!c || index < frozen || c.card || c.speech_warning) return [];
  const spoken = c.focus === "dialogue" || c.focus === "recording";
  if (
    !spoken &&
    (clips[index + 1]?.cutaways?.some((v) => v.bridge === "J") ||
      clips[index - 1]?.cutaways?.some((v) => v.bridge === "L"))
  )
    return [];
  const length = us(c.end) - us(c.start);
  if (length < 250000) return [];
  if (
    spoken &&
    (!montage ||
      length < 2000000 ||
      c.cutaways?.length ||
      !videos.find((v) => v.id === c.asset_id)?.metadata.has_audio)
  )
    return [];
  const width = spoken ? Math.min(4000000, Math.floor(length / 2)) : length;
  const occupied = new Map<string, number[][]>();
  const mark = (id: string, a: number, b: number) => {
    const list = occupied.get(id) ?? [];
    list.push([us(a), us(b)]);
    occupied.set(id, list);
  };
  for (const clip of clips) {
    mark(clip.asset_id, clip.start, clip.end);
    for (const v of clip.cutaways ?? [])
      mark(v.asset_id || clip.asset_id, v.start, v.start + v.seconds);
  }
  const flagged = new Set(
    clips.filter((x) => x.speech_warning).map((x) => x.asset_id),
  );
  return videos
    .flatMap((video) => {
      if (video.kind !== "video" || flagged.has(video.id)) return [];
      const spans = [...(occupied.get(video.id) || [])].sort(
        (a, b) => a[0] - b[0],
      );
      let cursor = 0,
        room = 0,
        at = 0;
      for (const [a, b] of [...spans, [video.duration_us, video.duration_us]]) {
        if (a - cursor > room) {
          room = a - cursor;
          at = cursor + Math.floor((room - width) / 2);
        }
        cursor = Math.max(cursor, b);
      }
      if (room < width) return [];
      const start = at / 1e6,
        seconds = width / 1e6;
      const next: Clip = { ...c };
      if (spoken) {
        next.cutaways = [
          {
            asset_id: video.id,
            start,
            seconds,
            offset: Math.floor((length - width) / 2) / 1e6,
          },
        ];
      } else {
        next.asset_id = video.id;
        next.start = start;
        next.end = (at + width) / 1e6;
        delete next.edit;
        delete next.continuous;
      }
      return [{ video, start, seconds, next, spoken }];
    })
    .sort(
      (a, b) =>
        Number(a.video.id === c.asset_id) - Number(b.video.id === c.asset_id),
    );
}

export function previewRanges(clips: Clip[], index: number) {
  if (!clips[index]) return [];
  return clips.slice(Math.max(0, index - 1), index + 1).map((clip, i) => {
    const { asset_id, start, end, effect } = clip;
    return i === 0 && index > 0
      ? { asset_id, start: Math.max(start, end - 3), end, effect }
      : { asset_id, start, end: Math.min(end, start + 3), effect };
  });
}

export function segmentTimes(clips: Clip[]) {
  let t = 0;
  return clips.map((clip) => {
    const start = t;
    const seconds = Math.max(0, clip.end - clip.start);
    t += seconds;
    return { start, seconds };
  });
}
