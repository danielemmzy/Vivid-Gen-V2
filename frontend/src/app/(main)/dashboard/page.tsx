import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { auth } from "~/lib/auth";
import { listGenerations } from "~/actions/generation";
import { getCreditBalance, getCreditTransactions } from "~/actions/credits";
import { listProjects } from "~/actions/projects";
import { HomeDashboard } from "~/components/home/home-dashboard";

export default async function Page() {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");

  // Credits/account reads are not gated by email verification, but the
  // generation and project routers are. Loading those for an unverified
  // account used to throw EMAIL_VERIFICATION_REQUIRED and 500 the whole
  // dashboard; render the readable shell plus a verification notice instead.
  const verified = session.user.emailVerified;
  const [{ generations }, balance, { transactions }, { projects }] =
    await Promise.all([
      verified ? listGenerations(50, 0) : { generations: [] },
      getCreditBalance(),
      getCreditTransactions(),
      verified ? listProjects() : { projects: [] },
    ]);

  return (
    <HomeDashboard
      user={{ name: session.user.name, email: session.user.email, image: session.user.image ?? null }}
      emailVerified={verified}
      generations={generations}
      balance={balance}
      transactions={transactions}
      projectsCount={projects.length}
      projects={projects}
    />
  );
}
