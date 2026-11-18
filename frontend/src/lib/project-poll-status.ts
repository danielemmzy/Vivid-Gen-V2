const PROJECT_IN_FLIGHT = new Set(["draft", "planning", "planned", "queued", "processing"]);
const SHOT_IN_FLIGHT = new Set(["pending", "queued", "processing"]);

export function isProjectInFlight(status: string): boolean {
  return PROJECT_IN_FLIGHT.has(status);
}

export function isShotInFlight(status: string): boolean {
  return SHOT_IN_FLIGHT.has(status);
}

export function shouldPollProject(
  projectStatus: string,
  shots: ReadonlyArray<{ status: string }>,
): boolean {
  return isProjectInFlight(projectStatus) || shots.some((shot) => isShotInFlight(shot.status));
}
