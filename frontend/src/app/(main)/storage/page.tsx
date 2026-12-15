import { HardDrive } from "lucide-react";
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { getStorageUsage, listStoredFiles } from "~/actions/storage";
import { StorageUsagePanel } from "~/components/storage-usage-panel";
import { StoredFilesPanel } from "~/components/stored-files-panel";
import { VerificationNotice } from "~/components/account/verification-notice";
import { auth } from "~/lib/auth";

export default async function StoragePage() {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");

  if (!session.user.emailVerified) {
    return (
      <main className="mx-auto max-w-5xl space-y-6 px-5 py-8 sm:px-8">
        <header className="space-y-2">
          <div className="text-muted-foreground flex items-center gap-2 text-sm">
            <HardDrive className="size-4" aria-hidden="true" />
            Your files
          </div>
          <h1 className="font-display text-3xl font-semibold tracking-tight">
            Storage
          </h1>
        </header>
        <VerificationNotice context="view your stored media" />
      </main>
    );
  }

  const [usage, filePage] = await Promise.all([
    getStorageUsage().catch(() => null),
    listStoredFiles().catch(() => null),
  ]);

  return (
    <main className="mx-auto max-w-5xl space-y-6 px-5 py-8 sm:px-8">
      <header className="space-y-2">
        <div className="text-muted-foreground flex items-center gap-2 text-sm">
          <HardDrive className="size-4" aria-hidden="true" />
          Your files
        </div>
        <h1 className="font-display text-3xl font-semibold tracking-tight">
          Storage
        </h1>
        <p className="text-muted-foreground max-w-2xl text-sm leading-relaxed">
          See the files Vivid has saved and uploads that are still in progress.
        </p>
      </header>
      <StorageUsagePanel initialUsage={usage} />
      <StoredFilesPanel
        initialFiles={filePage?.files ?? null}
        initialTotal={filePage?.total ?? 0}
        initialHasMore={filePage?.has_more ?? false}
        initialNextCursor={filePage?.next_cursor ?? null}
      />
    </main>
  );
}
