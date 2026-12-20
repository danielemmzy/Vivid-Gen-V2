import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { getStorageUsage, listStoredFiles } from "~/actions/storage";
import { StorageUsagePanel } from "~/components/storage-usage-panel";
import { StoredFilesPanel } from "~/components/stored-files-panel";
import { VerificationNotice } from "~/components/account/verification-notice";
import { auth } from "~/lib/auth";
import { SettingsSectionTabs } from "~/components/settings/settings-section-tabs";

export default async function StoragePage() {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");

  if (!session.user.emailVerified) {
    return (
      <main className="studio-page max-w-5xl space-y-6">
        <div className="studio-page-head">
          <div>
            <p className="studio-kicker">
              Studio workspace <span aria-hidden="true">/</span> Vault
            </p>
            <h1 className="studio-page-title">Storage</h1>
          </div>
        </div>
        <VerificationNotice context="view your stored media" />
      </main>
    );
  }

  const [usage, filePage] = await Promise.all([
    getStorageUsage().catch(() => null),
    listStoredFiles().catch(() => null),
  ]);

  return (
    <main className="studio-page max-w-5xl space-y-6">
      <div className="studio-page-head">
        <div>
          <p className="studio-kicker">
            Studio workspace <span aria-hidden="true">/</span> Vault
          </p>
          <h1 className="studio-page-title">Storage</h1>
          <p className="studio-page-sub">
            See the files Vivid has saved, the 30-day trash, and uploads that are
            still in progress.
          </p>
        </div>
      </div>
      <SettingsSectionTabs active="storage" />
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
