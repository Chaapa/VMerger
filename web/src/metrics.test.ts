import { describe, expect, it } from "vitest";
import { percentile, remainingTime, summarize } from "./metrics";
import type { Observation } from "./types";

it("estimates only from progress seen on this attempt", () => {
  const start = { time: 0, progress: 0.25 };
  const sample = { time: 60000, progress: 0.5 };
  expect(remainingTime(start, sample, 60000)).toBe("About 2 min left");
  expect(remainingTime(start, sample, 190000)).toBeNull();
  expect(remainingTime(start, { time: 3000, progress: 0.4 }, 3000)).toBeNull();
  expect(remainingTime(start, { time: 9000, progress: 0.1 }, 9000)).toBeNull();
});

describe("metric denominators", () => {
  it("keeps missing data distinct from zero", () => {
    expect(summarize([], "plan_valid")).toEqual({ n: 0, value: null });
    expect(percentile([], 0.95)).toBeNull();
  });
  it("uses a pooled denominator instead of averaging percentages", () => {
    const rows = [
      { metric: "x", numerator: 1, denominator: 1 },
      { metric: "x", numerator: 0, denominator: 9 },
    ] as Observation[];
    expect(summarize(rows, "x")).toEqual({ n: 2, value: 0.1 });
  });
  it("uses nearest rank and leaves the input unchanged", () => {
    const values = [10, 2, 1];
    expect(percentile(values, 0.5)).toBe(2);
    expect(percentile(values, 0.95)).toBe(10);
    expect(values).toEqual([10, 2, 1]);
  });
});
