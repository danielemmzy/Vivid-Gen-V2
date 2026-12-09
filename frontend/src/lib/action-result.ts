import { BackendError } from "~/lib/backend";

/**
 * Why server actions return this instead of throwing for expected failures.
 *
 * In a production Next.js build, an error thrown inside a server action is
 * redacted before it reaches the browser: the client receives
 * "An error occurred in the Server Components render. The specific message is
 * omitted in production builds…" with only a digest. That is exactly how a
 * 422 `PLAN_VALIDATION_FAILED` from the backend turned into a dead-end
 * "Continue" click — the per-scene reasons never arrived, and
 * `err instanceof BackendError` can never be true anyway because the class
 * identity does not survive serialization in dev or production.
 *
 * So: expected, actionable failures travel as data. Unexpected ones are still
 * thrown (and logged server-side with their digest), but the UI never has to
 * parse a redacted message to decide what to show.
 */
export type ActionFailure = {
  ok: false;
  code: string;
  message: string;
  errors: string[];
  status: number;
};

export type ActionResult<T> = { ok: true; data: T } | ActionFailure;

function toErrorList(details: Record<string, unknown> | undefined): string[] {
  if (!details) return [];
  const raw = details.errors;
  if (!Array.isArray(raw)) return [];
  return raw.filter((item): item is string => typeof item === "string");
}

export function actionFailure(error: unknown): ActionFailure {
  if (error instanceof BackendError) {
    return {
      ok: false,
      code: error.code ?? "BACKEND_ERROR",
      // The backend's message is written for the user ("This plan cannot be
      // approved as-is", "AI Director timed out"); the raw provider text stays
      // in `details`/server logs.
      message: error.message,
      errors: toErrorList(error.details),
      status: error.status,
    };
  }
  return {
    ok: false,
    code: "UNEXPECTED_ERROR",
    message:
      "We couldn't reach the server. Check your connection and try again — nothing was charged.",
    errors: [],
    status: 0,
  };
}
