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
  const page = session.user.emailVerified
    ? await listProjects(PAGE_SIZE, 0)
    : { projects: [], has_more: false };

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      <div>
        <h1 className="font-display text-3xl font-semibold">Projects</h1>
        <p className="text-muted-foreground mt-1 text-sm">
          Storyboard-driven video: define characters once, then generate
          consistent shots and assemble them.
        </p>
      </div>
      {!session.user.emailVerified ? (
        <VerificationNotice context="create and open production projects" />
      ) : (
        <ProjectsList projects={page.projects} initialHasMore={page.has_more} />
      )}
    </div>
  );
}
