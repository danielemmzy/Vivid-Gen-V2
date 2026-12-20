export type DubbingRequest = {
  source_video_s3_key: string;
  target_language: string;
  lip_sync: boolean;
};
export type DubbingSubmission = {
  request: DubbingRequest;
  idempotencyKey: string;
  /**
   * Persisted before any create() call with this identity leaves the browser.
   * A definitive pre-admission refusal can only release the very first
   * attempt; once an earlier attempt may have reached the server, only
   * authoritative evidence (a recovered result or admin resolution) may
   * clear the pending identity.
   */
  dispatched: boolean;
};
export type DubbingRefusal = {
  admission: "refused";
  idempotencyKey: string;
  generationCreated: false;
  reservationCreated: false;
  message: string;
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
    create: (
      request: DubbingRequest,
      key: string,
    ) => Promise<T | DubbingRefusal>;
  };
  onPending?: (pending: DubbingSubmission) => void;
  onRefused?: () => void;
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
  // Records written before dispatch tracking existed may already have been
  // sent; treat a missing marker conservatively as potentially dispatched.
  return { ...value, dispatched: value.dispatched !== false };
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
      dispatched: false,
    };
    // Persist the validated upload and exact intent BEFORE any generation call.
    // A failed storage write must not permit an unrecoverable paid submission.
    options.storage.setItem(storageKey, JSON.stringify(pending));
  }
  options.onPending?.(pending);
  const hadPriorDispatch = pending.dispatched === true;
  // Crash boundary: the attempt is recorded as possibly sent before the
  // request leaves the browser, so an interrupted response stays uncertain.
  pending = { ...pending, dispatched: true };
  options.storage.setItem(storageKey, JSON.stringify(pending));
  const result = await options.dependencies.create(
    pending.request,
    pending.idempotencyKey,
  );
  if (typeof result === "object" && result !== null && "admission" in result) {
    const refusal = result;
    if (
      refusal.admission !== "refused" ||
      refusal.idempotencyKey !== pending.idempotencyKey ||
      refusal.generationCreated !== false ||
      refusal.reservationCreated !== false
    ) {
      throw new Error(
        "The dubbing admission remains unconfirmed. Recover the existing submission.",
      );
    }
    if (hadPriorDispatch) {
      // This refusal only proves THIS retry was not admitted. An earlier
      // attempt with the same identity may already have reached the backend.
      throw new Error(
        "An earlier dubbing submission with this identity may already have been accepted. Recover it before starting another.",
      );
    }
    options.dependencies.complete(scope, pending.idempotencyKey);
    options.storage.removeItem(storageKey);
    options.onRefused?.();
    throw new Error(refusal.message);
  }
  options.dependencies.complete(scope, pending.idempotencyKey);
  options.storage.removeItem(storageKey);
  return result as T;
}
