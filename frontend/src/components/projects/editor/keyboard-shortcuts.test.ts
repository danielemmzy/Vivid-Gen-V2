import assert from "node:assert/strict";
import test from "node:test";
import { shouldIgnoreEditorShortcut } from "./keyboard-shortcuts.ts";

test("editor shortcuts leave focused controls and editable content alone", () => {
  for (const tagName of ["INPUT", "TEXTAREA", "SELECT", "BUTTON", "A"]) {
    assert.equal(
      shouldIgnoreEditorShortcut({ tagName }),
      true,
      `${tagName} should keep its native keyboard behavior`,
    );
  }

  assert.equal(
    shouldIgnoreEditorShortcut({ tagName: "DIV", isContentEditable: true }),
    true,
  );
  assert.equal(
    shouldIgnoreEditorShortcut({
      tagName: "SPAN",
      isInsideInteractiveControl: true,
    }),
    true,
  );
  assert.equal(
    shouldIgnoreEditorShortcut({ tagName: "DIV", role: "textbox" }),
    true,
  );
});

test("editor shortcuts remain available when focus is on the editor canvas", () => {
  assert.equal(shouldIgnoreEditorShortcut({ tagName: "BODY" }), false);
  assert.equal(
    shouldIgnoreEditorShortcut({ tagName: "DIV", role: "presentation" }),
    false,
  );
  assert.equal(shouldIgnoreEditorShortcut(null), false);
});
