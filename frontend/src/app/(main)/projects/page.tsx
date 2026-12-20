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

export default async function ProjectsPage() {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");

  // GET /projects is gated by require_verified_email on the backend. Show the
  // verification path instead of letting the 403 crash the page.
  let page: Awaited<ReturnType<typeof listProjects>> | null = null;
  if (session.user.emailVerified) {
    try {
      page = await listProjects(PAGE_SIZE, 0);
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
            Projects library
            {page ? (
              <span className="studio-page-count">
                {page.has_more ? `${page.projects.length}+` : page.projects.length}{" "}
                total
              </span>
            ) : null}
          </h1>
          <p className="studio-page-sub">
            Organize scenes, storyboards, and multi-shot cinematic productions,
            then open a project to review its plan and edit.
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
        />
      )}
    </div>
  );
}
