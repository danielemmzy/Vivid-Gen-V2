import test from "node:test";
import assert from "node:assert/strict";
import {
  validateAdminAction,
  validateCreditCorrectionForm,
  validateEvidenceForm,
} from "./admin-recovery-forms.ts";

void test("review actions require a concrete backend-valid next step", () => {
  assert.match(validateAdminAction("check") ?? "", /8 characters/);
  assert.equal(validateAdminAction("Reconcile provider request ID"), null);
});

void test("evidence fields follow the backend lengths", () => {
  assert.match(validateEvidenceForm("", "note") ?? "", /type/);
  assert.match(validateEvidenceForm("provider_check", " ") ?? "", /note/);
  assert.equal(
    validateEvidenceForm("provider_check", "Provider confirms request status"),
    null,
  );
});

void test("credit correction forms require a settled transaction, signed integer, and reason", () => {
  assert.match(
    validateCreditCorrectionForm("tx_1", "0", "Long enough reason here") ?? "",
    /non-zero/,
  );
  assert.match(
    validateCreditCorrectionForm("tx_1", "1.5", "Long enough reason here") ??
      "",
    /whole-credit/,
  );
  assert.match(
    validateCreditCorrectionForm("", "-5", "Long enough reason here") ?? "",
    /transaction ID/,
  );
  assert.match(
    validateCreditCorrectionForm("tx_1", "-5", "short") ?? "",
    /12 characters/,
  );
  assert.equal(
    validateCreditCorrectionForm("tx_1", "-5", "Reverse incorrect debit"),
    null,
  );
});
