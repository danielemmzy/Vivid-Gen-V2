import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { auth } from "~/lib/auth";
import { listGenerations } from "~/actions/generation";
import { getCreditBalance, getCreditTransactions } from "~/actions/credits";
import { listProjects } from "~/actions/projects";
import { HomeDashboard } from "~/components/home/home-dashboard";
import {
  formatDashboardCount,
  readDashboard,
} from "~/components/home/dashboard-data";

export default async function Page() {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");

  // Credits/account reads are not gated by email verification, but the
  // generation and project routers are. Loading those for an unverified
  // account used to throw EMAIL_VERIFICATION_REQUIRED and 500 the whole
  // dashboard; render the readable shell plus a verification notice instead.
  const verified = session.user.emailVerified;
  const [generationsResult, balanceResult, transactionsResult, projectsResult] =
    await Promise.all([
      readDashboard(
        verified
          ? listGenerations(50)
          : Promise.resolve({
              generations: [],
              limit: 0,
              offset: 0,
              has_more: false,
              next_cursor: null,
            }),
      ),
      readDashboard(getCreditBalance()),
      readDashboard(getCreditTransactions()),
      readDashboard(
        verified
          ? listProjects()
          : Promise.resolve({
              projects: [],
              limit: 0,
              offset: 0,
              archived: false,
              has_more: false,
              next_cursor: null,
            }),
      ),
    ]);

  const generations =
    generationsResult !== null ? generationsResult.generations : [];
  const balance = balanceResult;
  const transactions =
    transactionsResult !== null ? transactionsResult.transactions : [];
  const projects = projectsResult !== null ? projectsResult.projects : [];

  return (
    <HomeDashboard
      user={{
        name: session.user.name,
        email: session.user.email,
        image: session.user.image ?? null,
      }}
      emailVerified={verified}
      generations={generations}
      generationsHasMore={generationsResult?.has_more ?? false}
      balance={balance}
      transactions={transactions}
      projectsCount={
        projectsResult !== null
          ? formatDashboardCount(projects.length, projectsResult.has_more)
          : null
      }
      projects={projects}
      dataStatus={{
        generations: generationsResult !== null ? "ready" : "unavailable",
        balance: balanceResult !== null ? "ready" : "unavailable",
        transactions: transactionsResult !== null ? "ready" : "unavailable",
        projects: projectsResult !== null ? "ready" : "unavailable",
      }}
    />
  );
}
