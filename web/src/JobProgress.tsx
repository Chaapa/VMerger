import { useEffect, useState } from "react";
import type { Job } from "./types";
import { remainingTime } from "./metrics";

export function JobProgress({ job, title }: { job: Job; title: string }) {
  const running = job.status === "running";
  const progress = Math.min(1, Math.max(0, job.progress));
  const [base, setBase] = useState(() => ({ time: Date.now(), progress }));
  const [tick, setTick] = useState(Date.now);
  const [sample, setSample] = useState(base);
  useEffect(() => {
    if (!running) return;
    const id = window.setInterval(() => setTick(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [running]);
  useEffect(() => {
    const next = { time: Date.now(), progress };
    if (progress < sample.progress) setBase(next);
    setSample(next);
  }, [progress]);
  const eta = remainingTime(base, sample, tick);
  return (
    <div className="work-progress">
      <strong>
        {title}
        {running ? " · " + Math.round(progress * 100) + "%" : " · Queued"}
      </strong>
      {running && <progress aria-label={title} value={progress} max={1} />}
      <div>
        <span>
          {running
            ? job.checkpoint.stage || "Starting…"
            : "Waiting for a worker"}
        </span>
        {running && <span>{eta || "Estimating time…"}</span>}
      </div>
    </div>
  );
}
