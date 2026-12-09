export type ShotVersionState = {
  status: string;
  selected: boolean;
};

export function canSelectShotVersion(
  version: ShotVersionState,
  isSwitching: boolean,
): boolean {
  return !version.selected && version.status === "completed" && !isSwitching;
}
