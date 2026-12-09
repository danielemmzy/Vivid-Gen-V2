import Link from "next/link";

/**
 * Shown when the signed-in account has not verified its email yet. The
 * dashboard and libraries stay readable; only operations that the backend
 * gates behind `require_verified_email` (generation, uploads, productions,
 * workflows) are unavailable.
 */
export function VerificationNotice({
  context = "start generations and upload media",
}: {
  context?: string;
}) {
  return (
    <section
      role="status"
      className="rounded-xl border border-amber-400/30 bg-amber-400/10 p-4 text-amber-100"
    >
      <p className="text-sm font-medium">
        Verify your email to {context}.
      </p>
      <p className="mt-1 text-xs text-amber-100/80">
        Your account, credits and existing media stay available. If the email
        did not arrive, resend it from the verification page.
      </p>
      <Link
        href="/auth/email-verification"
        className="mt-3 inline-flex rounded-lg bg-amber-300 px-3 py-1.5 text-xs font-semibold text-amber-950 transition-colors hover:bg-amber-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-200 focus-visible:ring-offset-2 focus-visible:ring-offset-amber-950/40"
      >
        Verify email
      </Link>
    </section>
  );
}
