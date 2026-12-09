"use client";

import { Loader2, RotateCcw } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { getPlanJob, retryPlanJob, type PlanningJob } from "~/actions/director";
import { Button } from "~/components/ui/button";

const POLL_MS = 2500;
const STILL_WORKING_AFTER_SECONDS = 45;

function secondsSince(iso: string | null, nowMs: number): number | null {
  if (!iso) return null;
  const start = Date.parse(iso);
  if (Number.isNaN(start)) return null;
  return Math.max(0, Math.round((nowMs - start) / 1000));
}

/**
 * What the storyboard screen shows while the AI Director runs in the ARQ
 * worker.
 *
 * Why this exists: planning used to happen inside the "Continue" click, so the
 * screen sat frozen for the whole model call (9.8s-48.7s locally with the free
 * OpenRouter chain) and a reload lost the request entirely. The job now has a
 * durable row, so this polls it and survives a reload.
 *
 * Deliberately no percentage: the Director is one model call with a fallback
 * chain, not a measurable sequence of steps. A bar that jumps 30% -> 60% ->
 * 100% on a timer would be a lie about work that has not happened. Queue wait,
 * run time, and an honest "still working" note after a while are what we
 * actually know.
 */
export function PlanProgress({
  projectId,
  initialJob,
}: {
  projectId: string;
  initialJob: PlanningJob | null;
}) {
  const router = useRouter();
  const [job, setJob] = useState<PlanningJob | null>(initialJob);
  const [retrying, setRetrying] = useState(false);
  const [pollProblem, setPollProblem] = useState<string | null>(null);
  const [pollRound, setPollRound] = useState(0);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const failures = useRef(0);

  const jobId = job?.id ?? null;
  const jobStatus = job?.status ?? null;
  const inFlight = jobStatus === "queued" || jobStatus === "running";

  // Re-seed when the server component hands down a newer job (retry, or a
  // fresh page load after the worker moved the row on).
  useEffect(() => {
    setJob(initialJob);
    failures.current = 0;
    setPollProblem(null);
  }, [initialJob]);

  // Poll the job row while it is queued/running. A finished job is left alone
  // until the server component re-renders with a new one.
  useEffect(() => {
    if (!jobId || !inFlight) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      void (async () => {
        const result = await getPlanJob(projectId, jobId);
        if (cancelled) return;
        if (!result.ok) {
          failures.current += 1;
          if (result.code === "PLANNING_JOB_NOT_FOUND") {
            // The row is gone (cleaned up, or a stale poll). Stop here; reload
            // asks the server for the real state of the project.
            setPollProblem(result.message);
            return;
          }
          // A transient backend blip is not a planning failure: keep polling
          // and only say something once it looks like a pattern.
          if (failures.current >= 2) setPollProblem(result.message);
          setPollRound((n) => n + 1);
          return;
        }
        failures.current = 0;
        setPollProblem(null);
        setJob(result.data);
        if (result.data.status === "succeeded") {
          toast.success("Your storyboard is ready.");
          router.refresh();
        }
      })();
    }, POLL_MS);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [jobId, inFlight, projectId, router, pollRound]);

  // Local clock so the elapsed time moves between polls without asking the
  // server for it every second.
  useEffect(() => {
    if (!inFlight) return;
    const interval = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(interval);
  }, [inFlight]);

  async function onRetry() {
    if (!job) return;
    setRetrying(true);
    const result = await retryPlanJob(projectId, job.id);
    setRetrying(false);
    if (!result.ok) {
      toast.error(result.message);
      return;
    }
    setPollProblem(null);
    setJob(result.data);
    toast.success("Retrying your storyboard.");
  }

  if (!job) {
    // Planning that predates the job record (or a row that was cleaned up).
    // The project poll on this page still carries the status, so this is a
    // waiting screen, not a dead end.
    return (
      <div className="bg-card flex items-center gap-3 rounded-2xl border p-6">
        <Loader2 className="text-muted-foreground size-5 shrink-0 animate-spin" />
        <div>
          <p className="text-sm font-medium">Planning your storyboard</p>
          <p className="text-muted-foreground mt-1 text-xs">
            The AI Director is working on your scenes. This page updates on its own.
          </p>
        </div>
      </div>
    );
  }

  if (job.status === "failed") {
    return (
      <div className="space-y-3 rounded-2xl border p-6">
        <div>
          <p className="text-sm font-medium">We couldn&apos;t plan this storyboard</p>
          <p className="text-muted-foreground mt-1 text-sm">{job.error?.message ?? "Planning failed."}</p>
        </div>
        {job.error?.errors?.length ? (
          <ul className="text-muted-foreground list-disc space-y-1 pl-5 text-xs">
            {job.error.errors.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        ) : null}
        <p className="text-muted-foreground text-xs">No credits were used.</p>
        <Button onClick={() => void onRetry()} disabled={retrying} size="sm">
          <RotateCcw className="size-4" />
          {retrying ? "Retrying…" : "Try again"}
        </Button>
      </div>
    );
  }

  if (job.status === "succeeded") {
    return (
      <div className="bg-card flex items-center gap-3 rounded-2xl border p-6">
        <Loader2 className="text-muted-foreground size-5 shrink-0 animate-spin" />
        <p className="text-sm">Your storyboard is ready. Opening it now…</p>
      </div>
    );
  }

  const waitingForWorker = job.status === "queued";
  const elapsed = secondsSince(waitingForWorker ? job.created_at : job.started_at, nowMs);
  const longWait = elapsed !== null && elapsed >= STILL_WORKING_AFTER_SECONDS;

  return (
    <div className="bg-card space-y-3 rounded-2xl border p-6">
      <div className="flex items-start gap-3">
        <Loader2 className="text-muted-foreground mt-0.5 size-5 shrink-0 animate-spin" />
        <div className="min-w-0">
          <p className="text-sm font-medium">
            {waitingForWorker ? "Waiting for a free planning worker" : "Writing your storyboard"}
          </p>
          <p className="text-muted-foreground mt-1 text-sm">
            {waitingForWorker
              ? "Your request is queued. Nothing is being generated yet and no credits are being used."
              : "The AI Director is planning scenes from your brief. Nothing is being generated yet and no credits are being used."}
          </p>
          <p className="text-muted-foreground mt-2 text-xs">
            {elapsed !== null ? `${waitingForWorker ? "Waiting" : "Working"} for ${elapsed}s · ` : null}
            This page updates on its own, and you can reload it safely.
          </p>
          {longWait ? (
            <p className="text-muted-foreground mt-2 text-xs">
              Free models can take up to a minute when they fall back to the next provider. It has not
              stalled.
            </p>
          ) : null}
          {pollProblem ? (
            <p className="text-muted-foreground mt-2 text-xs">{pollProblem} We&apos;ll keep trying.</p>
          ) : null}
        </div>
      </div>
    </div>
  );
}
