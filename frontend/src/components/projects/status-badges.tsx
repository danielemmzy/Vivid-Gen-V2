import { Badge } from "~/components/ui/badge";
import { cn } from "~/lib/utils";

// Verified against backend/app/core/constants.py::ProjectStatus and ShotStatus.
const PROJECT_STATUS: Record<string, { label: string; className: string }> = {
  draft: { label: "Draft", className: "text-muted-foreground" },
  // gap-closure: these two states (a project between POST /plan and POST
  // /approve-plan) and "cancelled" existed on the backend enum from the
  // start of the AI Director work but were never in this map — they'd
  // have silently fallen through to the generic `status` fallback below.
  planning: { label: "Planning", className: "text-warning" },
  awaiting_approval: { label: "Awaiting approval", className: "text-warning" },
  cancelled: { label: "Cancelled", className: "text-muted-foreground" },
  generating: { label: "Generating", className: "text-warning" },
  assembling: { label: "Assembling", className: "text-warning" },
  ready: { label: "Ready", className: "text-success" },
  failed: { label: "Failed", className: "text-destructive" },
};

const SHOT_STATUS: Record<string, { label: string; className: string }> = {
  pending: { label: "Not submitted", className: "text-muted-foreground" },
  queued: { label: "Queued", className: "text-muted-foreground" },
  processing: { label: "Processing", className: "text-warning" },
  completed: { label: "Completed", className: "text-success" },
  failed: { label: "Failed", className: "text-destructive" },
};

// The polling decision that used to live here moved to
// `~/lib/project-poll-status` so it can be unit-tested without pulling in
// JSX — see project-poll-status.test.ts.

/** Shared label lookup so non-badge surfaces (chips, filters) stay consistent. */
export const PROJECT_STATUS_LABEL: Record<string, string> = Object.fromEntries(
  Object.entries(PROJECT_STATUS).map(([key, value]) => [key, value.label]),
);

export function ProjectStatusBadge({ status }: { status: string }) {
  const meta = PROJECT_STATUS[status] ?? { label: status, className: "text-muted-foreground" };
  return (
    <Badge variant="outline" className={cn("font-normal", meta.className)}>
      {meta.label}
    </Badge>
  );
}

export function ShotStatusBadge({ status }: { status: string }) {
  const meta = SHOT_STATUS[status] ?? { label: status, className: "text-muted-foreground" };
  return (
    <Badge variant="outline" className={cn("font-normal", meta.className)}>
      {meta.label}
    </Badge>
  );
}
