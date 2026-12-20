import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { auth } from "~/lib/auth";
import { listGenerations } from "~/actions/generation";
import { GenerationsLibrary } from "~/components/generations-library";
import { VerificationNotice } from "~/components/account/verification-notice";

const PAGE_SIZE = 50;

export default async function GenerationsPage() {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");

  // GET /generations is gated by require_verified_email on the backend. Show the
  // verification path instead of letting the 403 crash the page.
  let page: Awaited<ReturnType<typeof listGenerations>> = {
    generations: [],
    limit: PAGE_SIZE,
    offset: 0,
    has_more: false,
    next_cursor: null,
  };
  let initialError: string | null = null;
  if (session.user.emailVerified) {
    try {
      page = await listGenerations(PAGE_SIZE);
    } catch {
      // Do not turn an API/auth failure into an empty library. Keep diagnostic
      // details in server logs and show a safe, retryable customer message.
      initialError =
        "We couldn’t load your generations. Check your connection and try again.";
    }
  }

  return (
    <div className="studio-page">
      <div className="studio-page-head">
        <div>
          <p className="studio-kicker">
            Studio workspace <span aria-hidden="true">/</span> Library
          </p>
          <h1 className="studio-page-title">Generations</h1>
          <p className="studio-page-sub">
            Everything you&apos;ve created, across every workflow.
          </p>
        </div>
      </div>
      {!session.user.emailVerified ? (
        <div className="mb-6">
          <VerificationNotice context="start generations and see their results" />
        </div>
      ) : null}
      <GenerationsLibrary
        generations={page.generations}
        initialHasMore={page.has_more}
        initialNextCursor={page.next_cursor}
        isVerified={session.user.emailVerified}
        initialError={initialError}
      />
    </div>
  );
}
