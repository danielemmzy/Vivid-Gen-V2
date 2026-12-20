export type DubbingRequest = {
  source_video_s3_key: string;
  target_language: string;
  lip_sync: boolean;
};
export type DubbingSubmission = {
  request: DubbingRequest;
  idempotencyKey: string;
};
type SubmissionStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;
type SubmissionOptions<T> = {
  ownerId: string;
  file: File | null;
  settings: Omit<DubbingRequest, "source_video_s3_key">;
  storage: SubmissionStorage;
  dependencies: {
    upload: (file: File, purpose: string) => Promise<string>;
    begin: (scope: string, request: DubbingRequest) => Promise<string>;
    complete: (scope: string, key: string) => void;
    create: (request: DubbingRequest, key: string) => Promise<T>;
  };
  onPending?: (pending: DubbingSubmission) => void;
};

export function readDubbingSubmission(
  ownerId: string,
  storage: SubmissionStorage,
): DubbingSubmission | null {
  const raw = storage.getItem(`vivid:dubbing-submission:${ownerId}`);
  if (!raw) return null;
  const value = JSON.parse(raw) as DubbingSubmission;
  if (
    !value?.request ||
    typeof value.idempotencyKey !== "string" ||
    !value.idempotencyKey ||
    typeof value.request.source_video_s3_key !== "string" ||
    !value.request.source_video_s3_key ||
    typeof value.request.target_language !== "string" ||
    !value.request.target_language ||
    typeof value.request.lip_sync !== "boolean"
  ) {
    throw new Error(
      "The unresolved dubbing submission could not be recovered. Contact support before starting another.",
    );
  }
  return value;
}

export async function submitDubbing<T>(
  options: SubmissionOptions<T>,
): Promise<T> {
  const scope = `generation:dubbing:${options.ownerId}`;
  const storageKey = `vivid:dubbing-submission:${options.ownerId}`;
  let pending = readDubbingSubmission(options.ownerId, options.storage);
  if (pending) {
    if (
      options.file ||
      pending.request.target_language !== options.settings.target_language ||
      pending.request.lip_sync !== options.settings.lip_sync
    ) {
      throw new Error(
        "Recover the unresolved dubbing submission before changing its video or settings.",
      );
    }
  } else {
    if (!options.file) throw new Error("Upload a video first.");
    const request = {
      source_video_s3_key: await options.dependencies.upload(
        options.file,
        "dubbingSource",
      ),
      ...options.settings,
    };
    pending = {
      request,
      idempotencyKey: await options.dependencies.begin(scope, request),
    };
    // Persist the validated upload and exact intent BEFORE any generation call.
    // A failed storage write must not permit an unrecoverable paid submission.
    options.storage.setItem(storageKey, JSON.stringify(pending));
  }
  options.onPending?.(pending);
  const result = await options.dependencies.create(
    pending.request,
    pending.idempotencyKey,
  );
  options.dependencies.complete(scope, pending.idempotencyKey);
  options.storage.removeItem(storageKey);
  return result;
}
