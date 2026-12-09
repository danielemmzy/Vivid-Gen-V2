import type {
  DirectUploadProgress,
  DirectUploadStage,
} from "~/hooks/use-direct-upload";

export function DirectUploadStatus({
  progress,
  stage,
}: {
  progress: DirectUploadProgress | null;
  stage: DirectUploadStage | null;
}) {
  if (!progress || !stage) return null;

  return (
    <div
      className="space-y-1.5 rounded-md border px-3 py-2"
      role="status"
      aria-live="polite"
    >
      <div className="flex items-center justify-between gap-3 text-xs">
        <span>
          {stage === "validating"
            ? "Checking uploaded file…"
            : "Uploading file…"}
        </span>
        <span className="text-muted-foreground tabular-nums">
          {stage === "validating" ? "Checking" : `${progress.percent}%`}
        </span>
      </div>
      <div
        className="bg-muted h-1.5 overflow-hidden rounded-full"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={progress.percent}
        aria-label={
          stage === "validating"
            ? "Checking uploaded file"
            : "File upload progress"
        }
      >
        <div
          className="bg-primary h-full rounded-full transition-[width]"
          style={{ width: `${progress.percent}%` }}
        />
      </div>
    </div>
  );
}
