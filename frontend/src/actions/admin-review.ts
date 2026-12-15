"use server";

import { headers } from "next/headers";
import { auth } from "~/lib/auth";
import { backendFetch } from "~/lib/backend";
import { db } from "~/server/db";
import type { ReviewDecision } from "~/lib/admin-review-forms";

export type AdminRole = "admin" | "support" | "operator";
export type ReviewStatus = "open" | "in_review" | "resolved" | "escalated";
export interface AdminReviewEvent {
  actor_id: string;
  actor_role: string;
  action: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface AdminReviewCase {
  id: string;
  generation_id: string;
  user_id: string;
  provider: string | null;
  status: ReviewStatus;
  reason: string;
  evidence: Record<string, unknown>;
  detected_at: string;
  accepted_by: string | null;
  accepted_at: string | null;
  initial_action: string | null;
  decision: string | null;
  events: AdminReviewEvent[];
}

export interface AdminReviewPage {
  cases: AdminReviewCase[];
  next_cursor: string | null;
}

export async function listAdminReviewCases(
  status: ReviewStatus,
  cursor?: string | null,
  query?: string,
): Promise<AdminReviewPage> {
  const { userId, role } = await requireStaff();

  const params = new URLSearchParams({ status, limit: "50" });
  if (cursor) params.set("cursor", cursor);
  if (query?.trim()) params.set("q", query.trim());
  return backendFetch<AdminReviewPage>(
    userId,
    `/admin/review-cases?${params.toString()}`,
    { method: "GET" },
    role,
  );
}

export async function acceptAdminReviewCase(caseId: string, action: string) {
  const { userId, role } = await requireAdmin();
  const result = await backendFetch<{
    case_id: string;
    status: ReviewStatus;
    accepted_by: string;
  }>(
    userId,
    `/admin/review-cases/${caseId}/accept`,
    {
      method: "POST",
      body: JSON.stringify({ action: action.trim() }),
    },
    role,
  );
  return result;
}

export async function addAdminReviewEvidence(
  caseId: string,
  input: { evidence_type: string; note: string },
  idempotencyKey: string,
) {
  const { userId, role } = await requireStaff();
  return backendFetch<{
    case_id: string;
    evidence_recorded: boolean;
    duplicate: boolean;
  }>(
    userId,
    `/admin/review-cases/${caseId}/evidence`,
    {
      method: "POST",
      body: JSON.stringify({
        evidence_type: input.evidence_type.trim(),
        note: input.note.trim(),
      }),
      headers: { "Idempotency-Key": idempotencyKey },
    },
    role,
  );
}

export async function resolveAdminReviewCase(
  caseId: string,
  input: {
    decision: ReviewDecision;
    reason: string;
    provider_request_id?: string;
  },
) {
  const { userId, role } = await requireAdmin();
  return backendFetch<{
    case_id: string;
    generation_id: string;
    status: "resolved";
    decision: ReviewDecision;
  }>(
    userId,
    `/admin/review-cases/${caseId}/resolve`,
    {
      method: "POST",
      body: JSON.stringify({
        decision: input.decision,
        reason: input.reason.trim(),
        provider_request_id: trimmedOrNull(input.provider_request_id),
      }),
    },
    role,
  );
}

export async function observeAdminReviewCaseProviderStatus(caseId: string) {
  const { userId, role } = await requireAdmin();
  return backendFetch<{
    case_id: string;
    provider: "fal";
    provider_request_id: string;
    model_id: string;
    outcome:
      | "accepted"
      | "processing"
      | "completed"
      | "provider_terminal_failure";
    resolution_eligible: boolean;
    observed_at: string;
  }>(
    userId,
    `/admin/review-cases/${caseId}/observe-provider`,
    { method: "POST" },
    role,
  );
}

async function requireAdmin() {
  const identity = await requireStaff();
  if (identity.role !== "admin") throw new Error("Admin access is required.");
  return identity;
}

function trimmedOrNull(value?: string): string | null {
  const trimmed = value?.trim();
  if (trimmed === undefined || trimmed.length === 0) return null;
  return trimmed;
}

async function requireStaff(): Promise<{ userId: string; role: AdminRole }> {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) throw new Error("An authenticated staff session is required.");

  // Better Auth does not expose the role on its session. Read the authoritative
  // role from the auth-owned User record; never accept a browser-supplied role.
  const user = await db.user.findUnique({
    where: { id: session.user.id },
    select: { role: true },
  });
  if (
    user?.role !== "admin" &&
    user?.role !== "support" &&
    user?.role !== "operator"
  ) {
    throw new Error("Authorized operations access is required.");
  }
  return { userId: session.user.id, role: user.role };
}

export interface AdminSettlementCase {
  id: string;
  production_id: string;
  project_id: string;
  user_id: string;
  status: string;
  charged_credits: number;
  refund_credits: number;
  usable_outputs: Array<{
    generation_id: string | null;
    shot_id: string | null;
    scene_number: number | null;
    verification: string | null;
  }>;
  failed_scenes: Array<{
    scene_number: number | null;
    type: string | null;
    reason: string | null;
  }>;
  reason: string;
  response_deadline: string;
  user_decision: string | null;
  accepted_by: string | null;
  accepted_at: string | null;
  escalated_at: string | null;
  last_refund_error: string | null;
  events: AdminReviewEvent[];
}

export async function listAdminSettlementCases(
  status?: string,
): Promise<AdminSettlementCase[]> {
  const { userId, role } = await requireStaff();
  const response = await backendFetch<{ cases: AdminSettlementCase[] }>(
    userId,
    `/admin/production-settlements?limit=50${
      status ? `&status=${encodeURIComponent(status)}` : ""
    }`,
    { method: "GET" },
    role,
  );
  return response.cases;
}

export async function acceptAdminSettlementCase(
  caseId: string,
  action: string,
) {
  const { userId, role } = await requireAdmin();
  return backendFetch<{ case_id: string; status: string; accepted_by: string }>(
    userId,
    `/admin/production-settlements/${caseId}/accept`,
    { method: "POST", body: JSON.stringify({ action: action.trim() }) },
    role,
  );
}

export async function retryAdminSettlementRefund(
  caseId: string,
  action: string,
) {
  const { userId, role } = await requireAdmin();
  return backendFetch<{
    case_id: string;
    status: string;
    refund_credits: number;
  }>(
    userId,
    `/admin/production-settlements/${caseId}/retry-refund`,
    { method: "POST", body: JSON.stringify({ action: action.trim() }) },
    role,
  );
}

export interface CreditCorrection {
  id: string;
  user_id: string;
  source_transaction_id: string;
  amount: number;
  reason: string;
  status: "pending" | "applied" | "rejected";
  requested_by: string;
  requested_at: string;
  approved_by: string | null;
  approved_at: string | null;
  applied_transaction_id: string | null;
}

export interface CreditCorrectionEvent {
  actor_id: string;
  actor_role: string;
  action: string;
  details: Record<string, unknown>;
  created_at: string;
}

export async function listCreditCorrections(
  status: CreditCorrection["status"] = "pending",
): Promise<CreditCorrection[]> {
  const { userId, role } = await requireAdmin();
  const response = await backendFetch<{ corrections: CreditCorrection[] }>(
    userId,
    `/admin/credits/corrections?status=${status}&limit=50`,
    { method: "GET" },
    role,
  );
  return response.corrections;
}

export async function requestCreditCorrection(
  input: { source_transaction_id: string; amount: number; reason: string },
  idempotencyKey: string,
) {
  const { userId, role } = await requireAdmin();
  return backendFetch<{
    correction_id: string;
    status: string;
    created: boolean;
  }>(
    userId,
    "/admin/credits/corrections",
    {
      method: "POST",
      body: JSON.stringify({ ...input, reason: input.reason.trim() }),
      headers: { "Idempotency-Key": idempotencyKey },
    },
    role,
  );
}

export async function approveCreditCorrection(correctionId: string) {
  const { userId, role } = await requireAdmin();
  return backendFetch<{
    correction_id: string;
    status: string;
    approved_by: string;
  }>(
    userId,
    `/admin/credits/corrections/${correctionId}/approve`,
    { method: "POST" },
    role,
  );
}

export async function rejectCreditCorrection(
  correctionId: string,
  reason: string,
) {
  const { userId, role } = await requireAdmin();
  return backendFetch<{
    correction_id: string;
    status: string;
    approved_by: string | null;
  }>(
    userId,
    `/admin/credits/corrections/${correctionId}/reject`,
    { method: "POST", body: JSON.stringify({ reason: reason.trim() }) },
    role,
  );
}

export async function listCreditCorrectionEvents(
  correctionId: string,
): Promise<CreditCorrectionEvent[]> {
  const { userId, role } = await requireAdmin();
  const response = await backendFetch<{ events: CreditCorrectionEvent[] }>(
    userId,
    `/admin/credits/corrections/${correctionId}/events`,
    { method: "GET" },
    role,
  );
  return response.events;
}
