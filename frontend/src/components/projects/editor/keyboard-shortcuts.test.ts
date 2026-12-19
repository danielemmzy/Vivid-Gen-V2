import assert from "node:assert/strict";
import test from "node:test";
import {
  getEditorKeyboardAction,
  nextEditorPlayhead,
  shouldIgnoreEditorShortcut,
} from "./keyboard-shortcuts.ts";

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

test("timeline transport shortcuts map to supported playhead actions", () => {
  const canvas = { tagName: "BODY" };
  assert.equal(getEditorKeyboardAction(" ", canvas), "toggle-play");
  assert.equal(getEditorKeyboardAction("ArrowLeft", canvas), "seek-backward");
  assert.equal(getEditorKeyboardAction("ArrowRight", canvas), "seek-forward");
  assert.equal(getEditorKeyboardAction("Home", canvas), "seek-start");
  assert.equal(getEditorKeyboardAction("End", canvas), "seek-end");
  assert.equal(getEditorKeyboardAction("z", canvas), null);
  assert.equal(getEditorKeyboardAction(" ", canvas, { ctrlKey: true }), null);
});

test("timeline transport shortcuts do not steal keys from controls", () => {
  assert.equal(getEditorKeyboardAction(" ", { tagName: "INPUT" }), null);
  assert.equal(getEditorKeyboardAction("ArrowLeft", { tagName: "BUTTON" }), null);
  assert.equal(getEditorKeyboardAction("ArrowRight", { role: "textbox" }), null);
  assert.equal(
    getEditorKeyboardAction("Home", { isInsideInteractiveControl: true }),
    null,
  );
});

test("timeline seek actions stay within the project duration", () => {
  assert.equal(nextEditorPlayhead("seek-backward", 0.2, 30), 0);
  assert.equal(nextEditorPlayhead("seek-forward", 29.8, 30), 30);
  assert.equal(nextEditorPlayhead("seek-start", 12, 30), 0);
  assert.equal(nextEditorPlayhead("seek-end", 12, 30), 30);
});
