import type { Observation } from "./types";

type Sample = { time: number; progress: number };

// Each worker has its own progress scale. Estimate only from observed movement,
// dropping stale estimates when a long stage stalls or the worker restarts.
export function remainingTime(base: Sample, sample: Sample, now: number) {
  const elapsed = sample.time - base.time;
  const delta = sample.progress - base.progress;
  if (elapsed < 8000 || delta < 0.03 || sample.progress >= 1) return null;
  const predicted = ((1 - sample.progress) * elapsed) / delta;
  const age = Math.max(0, now - sample.time);
  if (age >= predicted || age > Math.max(60000, predicted / 2)) return null;
  const minutes = (predicted - age) / 60000;
  return minutes < 1
    ? "Under a minute left"
    : "About " + Math.round(minutes) + " min left";
}

export function summarize(rows: Observation[], metric: string) {
  const data = rows.filter((r) => r.metric === metric);
  const ratios = data.filter(
    (r) => r.numerator !== null && r.denominator !== null,
  );
  const denominator = ratios.reduce((s, r) => s + r.denominator!, 0);
  return {
    n: data.length,
    value: denominator
      ? ratios.reduce((s, r) => s + r.numerator!, 0) / denominator
      : null,
  };
}

export function percentile(values: number[], p: number): number | null {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.max(0, Math.ceil(p * sorted.length) - 1)];
}
