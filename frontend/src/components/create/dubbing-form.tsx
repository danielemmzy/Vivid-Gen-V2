"use client";

import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { createDubbingWorkflow } from "~/actions/workflows";
import type { GenerationResult } from "~/actions/generation";
import { FileDropInput } from "~/components/file-drop-input";
import { DirectUploadStatus } from "~/components/create/direct-upload-status";
import { GenerationResultPanel } from "~/components/generation-result-panel";
import { Button } from "~/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "~/components/ui/select";
import { Switch } from "~/components/ui/switch";
import { useDirectUpload } from "~/hooks/use-direct-upload";
import {
  readDubbingSubmission,
  submitDubbing,
  type DubbingSubmission,
} from "~/lib/dubbing-submission";
import {
  beginIdempotentAction,
  completeIdempotentAction,
} from "~/lib/idempotency-key";

const LANGUAGES = [
  { code: "es", label: "Spanish" },
  { code: "fr", label: "French" },
  { code: "de", label: "German" },
  { code: "pt", label: "Portuguese" },
  { code: "hi", label: "Hindi" },
  { code: "ja", label: "Japanese" },
  { code: "ko", label: "Korean" },
  { code: "zh", label: "Chinese (Mandarin)" },
  { code: "ar", label: "Arabic" },
];

export function DubbingForm({ ownerId }: { ownerId: string }) {
  const [file, setFile] = useState<File | null>(null);
  const [targetLanguage, setTargetLanguage] = useState("es");
  const [lipSync, setLipSync] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<GenerationResult | null>(null);
  const [pending, setPending] = useState<DubbingSubmission | null>(null);
  const [ready, setReady] = useState(false);
  const [recoveryError, setRecoveryError] = useState(false);
  const inFlight = useRef(false);
  const { upload, uploading, progress, stage } = useDirectUpload();

  useEffect(() => {
    try {
      const saved = readDubbingSubmission(ownerId, sessionStorage);
      setPending(saved);
      if (saved) {
        setTargetLanguage(saved.request.target_language);
        setLipSync(saved.request.lip_sync);
      }
      setReady(true);
    } catch {
      setRecoveryError(true);
      toast.error(
        "Your saved dubbing submission could not be recovered. Contact support before starting another.",
      );
    }
  }, [ownerId]);

  async function onSubmit() {
    if (!ready || inFlight.current) return;
    if (!file && !pending) {
      toast.error("Upload a video first.");
      return;
    }
    inFlight.current = true;
    setSubmitting(true);
    try {
      const generation = await submitDubbing({
        ownerId,
        file: pending ? null : file,
        settings: { target_language: targetLanguage, lip_sync: lipSync },
        storage: sessionStorage,
        dependencies: {
          upload,
          begin: beginIdempotentAction,
          create: createDubbingWorkflow,
          complete: completeIdempotentAction,
        },
        onPending: (saved) => {
          setPending(saved);
          setFile(null);
        },
        onRefused: () => {
          setPending(null);
          setFile(file);
        },
      });
      setPending(null);
      setResult(generation);
    } catch (err) {
      toast.error(
        err instanceof Error ? err.message : "Couldn't start dubbing.",
      );
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  const busy = submitting || uploading;

  return (
    <div className="space-y-4">
      {recoveryError && (
        <p role="alert" className="text-destructive text-sm">
          Your saved submission could not be recovered. Contact support before
          starting another dubbing request.
        </p>
      )}
      <FileDropInput
        accept="video/*"
        label="Drop a video, or click to browse"
        preview="video"
        onFile={setFile}
        disabled={busy || !!pending || !ready}
      />
      {pending && (
        <p role="status" className="text-muted-foreground text-sm">
          A previous submission has not been confirmed. Recover it using the
          same uploaded video and settings before starting another.
        </p>
      )}
      <DirectUploadStatus progress={progress} stage={stage} />
      <Select
        value={targetLanguage}
        onValueChange={setTargetLanguage}
        disabled={busy || !!pending || !ready}
      >
        <SelectTrigger className="w-full">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {LANGUAGES.map((l) => (
            <SelectItem key={l.code} value={l.code}>
              {l.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <label className="flex items-center justify-between rounded-lg border p-3">
        <p className="text-sm font-medium">Lip-sync</p>
        <Switch
          checked={lipSync}
          onCheckedChange={setLipSync}
          disabled={busy || !!pending || !ready}
        />
      </label>
      <div className="flex justify-end border-t pt-4">
        <Button
          onClick={() => void onSubmit()}
          disabled={busy || !ready || (!file && !pending)}
        >
          {uploading
            ? "Uploading\u2026"
            : submitting
              ? "Starting\u2026"
              : pending
                ? "Recover submission"
                : "Dub video"}
        </Button>
      </div>
      {result && <GenerationResultPanel initial={result} />}
    </div>
  );
}
