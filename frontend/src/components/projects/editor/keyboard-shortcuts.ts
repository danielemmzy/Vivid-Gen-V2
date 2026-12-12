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
