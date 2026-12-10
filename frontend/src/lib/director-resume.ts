import type {
  DirectorPlanInput,
  DirectorProjectInput,
} from "./director-submission";

export type DirectorResume = {
  projectInput: DirectorProjectInput;
  planInput: DirectorPlanInput;
  idempotencyKey: string;
  projectId?: string;
};

const prefix = "vivid:director-resume:";

function browserStorage(): Storage | null {
  return typeof window === "undefined" ? null : window.sessionStorage;
}

export function readDirectorResume(
  scope: string,
  storage = browserStorage(),
): DirectorResume | null {
  if (!storage) return null;
  const raw = storage.getItem(`${prefix}${scope}`);
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as DirectorResume;
    if (
      typeof value.idempotencyKey !== "string" ||
      !value.projectInput ||
      !value.planInput
    ) {
      storage.removeItem(`${prefix}${scope}`);
      return null;
    }
    return value;
  } catch {
    storage.removeItem(`${prefix}${scope}`);
    return null;
  }
}

export function saveDirectorResume(
  scope: string,
  value: DirectorResume,
  storage = browserStorage(),
): void {
  storage?.setItem(`${prefix}${scope}`, JSON.stringify(value));
}

export function clearDirectorResume(
  scope: string,
  storage = browserStorage(),
): void {
  storage?.removeItem(`${prefix}${scope}`);
}
