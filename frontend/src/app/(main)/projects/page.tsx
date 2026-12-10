import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { auth } from "~/lib/auth";
import { listProjects } from "~/actions/projects";
import { ProjectsList } from "~/components/projects/projects-list";
import { VerificationNotice } from "~/components/account/verification-notice";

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
    <div className="mx-auto w-full max-w-7xl space-y-7 px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
      <div className="flex flex-col gap-3 border-b pb-6 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-muted-foreground font-data text-[0.65rem] font-semibold tracking-[0.16em] uppercase">
            Studio workspace / productions
          </p>
          <h1 className="font-display mt-2 text-3xl font-semibold tracking-tight sm:text-4xl">
            Projects
          </h1>
          <p className="text-muted-foreground mt-2 max-w-2xl text-sm leading-relaxed">
            Organize storyboards and multi-shot productions, then open a project
            to review its plan, shots, and edit.
          </p>
        </div>
      </div>
      {!session.user.emailVerified ? (
        <VerificationNotice context="create and open production projects" />
      ) : page === null ? (
        <div
          className="rounded-xl border border-dashed px-5 py-16 text-center"
          role="alert"
        >
          <p className="text-base font-medium">Projects are unavailable</p>
          <p className="text-muted-foreground mx-auto mt-2 max-w-md text-sm">
            We couldn&apos;t load your projects right now. Refresh to try again.
          </p>
        </div>
      ) : (
        <ProjectsList projects={page.projects} initialHasMore={page.has_more} />
      )}
    </div>
  );
}
