import { headers } from "next/headers";
import { notFound, redirect } from "next/navigation";
import {
  listAdminReviewCases,
  listAdminSettlementCases,
  listCreditCorrections,
} from "~/actions/admin-review";
import { AdminRecoveryWorkspace } from "~/components/admin/admin-recovery-workspace";
import { auth } from "~/lib/auth";
import { db } from "~/server/db";

export default async function AdminReviewPage() {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");
  const user = await db.user.findUnique({
    where: { id: session.user.id },
    select: { role: true },
  });
  if (
    user?.role !== "admin" &&
    user?.role !== "support" &&
    user?.role !== "operator"
  )
    notFound();
  const canAdminister = user.role === "admin";

  const [cases, settlements, corrections] = await Promise.all([
    listAdminReviewCases("open").catch(() => null),
    listAdminSettlementCases().catch(() => null),
    canAdminister
      ? listCreditCorrections("pending").catch(() => null)
      : Promise.resolve(null),
  ]);
  return (
    <AdminRecoveryWorkspace
      initialCases={cases?.cases ?? null}
      initialNextCursor={cases?.next_cursor ?? null}
      initialSettlements={settlements}
      initialCorrections={corrections}
      canAdminister={canAdminister}
      currentAdminId={session.user.id}
    />
  );
}
