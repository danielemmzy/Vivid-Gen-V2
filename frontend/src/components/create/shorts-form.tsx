"use client";

import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { createShortsWorkflow, getShortsStatus } from "~/actions/workflows";
import { FileDropInput } from "~/components/file-drop-input";
import { DirectUploadStatus } from "~/components/create/direct-upload-status";
import { Button } from "~/components/ui/button";
import { useDirectUpload } from "~/hooks/use-direct-upload";

interface Clip {
  id: string;
  s3_key: string;
  duration_seconds: number;
  metadata: Record<string, unknown>;
}

export function ShortsForm() {
  const [file, setFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [projectId, setProjectId] = useState<string | null>(null);
  const [clips, setClips] = useState<Clip[]>([]);
  const [jobStatus, setJobStatus] = useState<
    "idle" | "processing" | "completed" | "failed"
  >("idle");
  const [jobError, setJobError] = useState("");
  const { upload, uploading, progress, stage } = useDirectUpload();

  async function recover(sourceKey: string) {
    try {
      const status = await getShortsStatus({ source_video_s3_key: sourceKey });
      setProjectId(status.project_id);
      setClips(status.clips);
      setJobStatus(status.job_status);
      setJobError(status.error ?? "");
      if (status.job_status === "completed" && status.clips.length > 0) {
        toast.success("Recovered the Shorts that finished on the server.");
      } else if (status.job_status === "processing") {
        toast.message(
          "That video is still processing. Refresh in a moment to see the clips.",
        );
      }
      return status;
    } catch {
      setJobStatus("failed");
      setJobError(
        "This run could not be recovered. Upload the video again to retry.",
      );
      return null;
    }
  }

  async function onSubmit() {
    if (!file) {
      toast.error("Upload a video first.");
      return;
    }
    setSubmitting(true);
    setJobError("");
    setJobStatus("processing");
    let sourceKey: string | null = null;
    try {
      sourceKey = await upload(file, "shortsSource");
      const result = await createShortsWorkflow({
        source_video_s3_key: sourceKey,
      });
      setProjectId(result.project_id);
      setClips(result.clips);
      setJobStatus("completed");
      if (result.clips.length === 0) {
        toast.error("No highlights were found in this video's transcript.");
      }
    } catch (err) {
      const message =
        err instanceof Error ? err.message : "Couldn't process that video.";
      // The worker may have finished after the response was lost: read the
      // persisted run back before telling the customer to start over.
      if (sourceKey) {
        const recovered = await recover(sourceKey);
        if (recovered?.job_status === "completed") return;
        if (recovered?.job_status === "processing") return;
      }
      setJobStatus("failed");
      setJobError(message);
      toast.error(message);
    } finally {
      setSubmitting(false);
    }
  }

  const busy = submitting || uploading;

  return (
    <div className="space-y-4">
      <FileDropInput
        accept="video/*"
        label="Drop a video, or click to browse"
        preview="video"
        onFile={setFile}
        disabled={busy}
      />
      <DirectUploadStatus progress={progress} stage={stage} />
      {jobError ? (
        <p role="alert" className="text-destructive text-sm">
          {jobError}
        </p>
      ) : null}
      {jobStatus === "processing" ? (
        <p className="text-muted-foreground text-sm" role="status">
          Finding highlights. You can leave this page — the run is recorded
          against your account and can be reopened.
        </p>
      ) : null}
      <div className="flex justify-end border-t pt-4">
        <Button onClick={() => void onSubmit()} disabled={busy}>
          {uploading
            ? "Uploading\u2026"
            : submitting
              ? "Finding highlights\u2026"
              : "Find Shorts"}
        </Button>
      </div>

      {projectId && clips.length > 0 && (
        <div className="space-y-2 rounded-lg border p-4">
          <p className="text-sm font-medium">
            {clips.length} clip{clips.length === 1 ? "" : "s"} found
          </p>
          {clips.map((clip) => (
            <div
              key={clip.id}
              className="flex items-center justify-between gap-3 rounded-lg border p-2"
            >
              <div className="min-w-0">
                <p className="truncate text-sm">
                  {typeof clip.metadata.reason === "string"
                    ? clip.metadata.reason
                    : "Highlight"}
                </p>
                <p className="text-muted-foreground font-data text-xs">
                  {clip.duration_seconds.toFixed(1)}s
                </p>
              </div>
            </div>
          ))}
          <Button asChild variant="outline" size="sm" className="mt-2">
            <Link href={`/projects/${projectId}`}>View project</Link>
          </Button>
        </div>
      )}
    </div>
  );
}
