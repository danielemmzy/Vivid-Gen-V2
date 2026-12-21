import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { auth } from "~/lib/auth";
import { listProjects } from "~/actions/projects";
import {
  NewProjectDialog,
  ProjectsList,
} from "~/components/projects/projects-list";
import { VerificationNotice } from "~/components/account/verification-notice";
import { ProjectsLoadError } from "~/components/projects/projects-load-error";

const PAGE_SIZE = 50;

/** Status values the backend accepts on `GET /projects?status=`. */
const STATUS_VALUES = [
  "draft",
  "planning",
  "awaiting_approval",
  "cancelled",
  "generating",
  "assembling",
  "ready",
  "failed",
] as const;

type SearchParams = Record<string, string | string[] | undefined>;

function firstValue(value: string | string[] | undefined) {
  if (Array.isArray(value)) return value[0] ?? "";
  return value ?? "";
}

export default async function ProjectsPage({
  searchParams,
}: {
  searchParams?: Promise<SearchParams>;
}) {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");

  // The library is deep-linkable: `?q=` and `?status=` are applied by the
  // server so a filtered (or genuinely empty) result is the real first paint
  // rather than an unfiltered page that only looks filtered.
  const params = (await searchParams) ?? {};
  const query = firstValue(params.q).trim().slice(0, 200);
  const requestedStatus = firstValue(params.status);
  const status = (STATUS_VALUES as readonly string[]).includes(requestedStatus)
    ? requestedStatus
    : "";
  const archived = firstValue(params.archived) === "true";

  // GET /projects is gated by require_verified_email on the backend. Show the
  // verification path instead of letting the 403 crash the page.
  let page: Awaited<ReturnType<typeof listProjects>> | null = null;
  if (session.user.emailVerified) {
    try {
      page = await listProjects(PAGE_SIZE, 0, query, status, null, archived);
    } catch {
      page = null;
    }
  }

  return (
    <div className="studio-page">
      <div className="studio-page-head">
        <div>
          <p className="studio-kicker">
            Studio workspace <span aria-hidden="true">/</span> Productions
          </p>
          <h1 className="studio-page-title">
            {archived ? "Archived projects" : "Projects library"}
            {page ? (
              <span className="studio-page-count">
                {page.has_more ? `${page.projects.length}+` : page.projects.length}{" "}
                total
              </span>
            ) : null}
          </h1>
          <p className="studio-page-sub">
            {archived
              ? "Archived productions keep their clips, renders and history. Restoring one is refused while another project is still active."
              : "Organize scenes, storyboards, and multi-shot cinematic productions, then open a project to review its plan and edit."}
          </p>
        </div>
        {session.user.emailVerified ? (
          <div className="flex items-center gap-2">
            <NewProjectDialog label="New project" />
          </div>
        ) : null}
      </div>
      {!session.user.emailVerified ? (
        <VerificationNotice context="create and open production projects" />
      ) : page === null ? (
        <ProjectsLoadError />
      ) : (
        <ProjectsList
          projects={page.projects}
          initialHasMore={page.has_more}
          initialNextCursor={page.next_cursor}
          initialQuery={query}
          initialStatus={status || "all"}
          initialArchived={archived}
        />
      )}
    </div>
  );
}
