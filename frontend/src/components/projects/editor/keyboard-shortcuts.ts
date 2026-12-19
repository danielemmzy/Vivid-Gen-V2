export function shouldIgnoreEditorShortcut(
  target: {
    tagName?: string;
    isContentEditable?: boolean;
    isInsideInteractiveControl?: boolean;
    role?: string | null;
  } | null,
): boolean {
  if (!target) return false;
  return (
    target.isContentEditable === true ||
    target.isInsideInteractiveControl === true ||
    target.role === "textbox" ||
    ["INPUT", "TEXTAREA", "SELECT", "BUTTON", "A"].includes(
      target.tagName?.toUpperCase() ?? "",
    )
  );
}

export type EditorKeyboardAction =
  | "toggle-play"
  | "seek-backward"
  | "seek-forward"
  | "seek-start"
  | "seek-end";

export function getEditorKeyboardAction(
  key: string,
  target: Parameters<typeof shouldIgnoreEditorShortcut>[0],
  modifiers: {
    altKey?: boolean;
    ctrlKey?: boolean;
    metaKey?: boolean;
    shiftKey?: boolean;
  } = {},
): EditorKeyboardAction | null {
  if (
    shouldIgnoreEditorShortcut(target) ||
    modifiers.altKey ||
    modifiers.ctrlKey ||
    modifiers.metaKey ||
    modifiers.shiftKey
  ) {
    return null;
  }

  switch (key) {
    case " ":
      return "toggle-play";
    case "ArrowLeft":
      return "seek-backward";
    case "ArrowRight":
      return "seek-forward";
    case "Home":
      return "seek-start";
    case "End":
      return "seek-end";
    default:
      return null;
  }
}

export function nextEditorPlayhead(
  action: Exclude<EditorKeyboardAction, "toggle-play">,
  current: number,
  duration: number,
): number {
  switch (action) {
    case "seek-backward":
      return Math.max(0, current - 0.5);
    case "seek-forward":
      return Math.min(duration, current + 0.5);
    case "seek-start":
      return 0;
    case "seek-end":
      return duration;
  }
}
