"use client";

import { useState } from "react";
import { completeUpload, getPresignedUrl } from "~/actions/generation";

const uploadedByFile = new WeakMap<File, Map<string, string>>();
const uploadsInFlight = new WeakMap<File, Map<string, Promise<string>>>();

export type DirectUploadProgress = {
  loaded: number;
  total: number;
  percent: number;
};

export type DirectUploadStage = "uploading" | "validating";

function putWithProgress(
  url: string,
  contentType: string,
  file: File,
  onProgress?: (progress: DirectUploadProgress) => void,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("PUT", url);
    request.setRequestHeader("Content-Type", contentType);
    request.upload.addEventListener("progress", (event) => {
      if (!event.lengthComputable || event.total <= 0) return;
      onProgress?.({
        loaded: event.loaded,
        total: event.total,
        percent: Math.min(100, Math.round((event.loaded / event.total) * 100)),
      });
    });
    request.addEventListener("load", () => {
      if (request.status >= 200 && request.status < 300) resolve();
      else reject(new Error("Upload failed. Please try again."));
    });
    request.addEventListener("error", () =>
      reject(new Error("Upload failed. Check your connection and try again.")),
    );
    request.addEventListener("abort", () =>
      reject(new Error("Upload was interrupted. Please try again.")),
    );
    request.send(file);
  });
}

export async function uploadDirectFileOnce(
  file: File,
  purpose: string,
  onProgress?: (progress: DirectUploadProgress) => void,
  onStage?: (stage: DirectUploadStage) => void,
): Promise<string> {
  const existing = uploadedByFile.get(file)?.get(purpose);
  if (existing) return existing;
  const pending = uploadsInFlight.get(file)?.get(purpose);
  if (pending) return pending;

  const uploadPromise = (async () => {
    const {
      url,
      key,
      upload_id: uploadId,
    } = await getPresignedUrl(file.name, file.type, purpose, file.size);
    await putWithProgress(url, file.type, file, onProgress);
    onStage?.("validating");
    const completed = await completeUpload(uploadId);
    const keys = uploadedByFile.get(file) ?? new Map<string, string>();
    keys.set(purpose, completed.key);
    uploadedByFile.set(file, keys);
    return completed.key;
  })();
  const pendingByPurpose =
    uploadsInFlight.get(file) ?? new Map<string, Promise<string>>();
  pendingByPurpose.set(purpose, uploadPromise);
  uploadsInFlight.set(file, pendingByPurpose);
  try {
    return await uploadPromise;
  } finally {
    pendingByPurpose.delete(purpose);
  }
}

/**
 * Same presign-then-PUT pattern already used in
 * components/modals/photo-to-video-modal.tsx, extracted so new Create
 * pages don't each reimplement it. Calls the verified
 * POST /uploads/presign endpoint, then PUTs directly to S3.
 */
export function useDirectUpload() {
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState<DirectUploadProgress | null>(null);
  const [stage, setStage] = useState<DirectUploadStage | null>(null);

  async function upload(file: File, purpose: string): Promise<string> {
    if (uploadedByFile.get(file)?.has(purpose))
      return uploadedByFile.get(file)!.get(purpose)!;
    setUploading(true);
    setProgress({ loaded: 0, total: file.size, percent: 0 });
    setStage("uploading");
    try {
      return await uploadDirectFileOnce(
        file,
        purpose,
        setProgress,
        (nextStage) => {
          setStage(nextStage);
          if (nextStage === "validating") {
            setProgress((current) =>
              current
                ? { ...current, loaded: current.total, percent: 100 }
                : current,
            );
          }
        },
      );
    } finally {
      setUploading(false);
      setProgress(null);
      setStage(null);
    }
  }

  return { upload, uploading, progress, stage };
}
