import { listBrandKits } from "~/actions/brand-kits";
import { getUsageSummary } from "~/actions/usage";
import { BrandKitsList } from "~/components/brand-kits-list";
import { SettingsSectionTabs } from "~/components/settings/settings-section-tabs";

export default async function BrandKitsPage() {
  const [{ brand_kits }, usage] = await Promise.all([
    listBrandKits(),
    getUsageSummary(),
  ]);
  return (
    <div className="studio-page max-w-5xl space-y-6">
      <div className="studio-page-head">
        <div>
          <p className="studio-kicker">
            Studio workspace <span aria-hidden="true">/</span> Settings
          </p>
          <h1 className="studio-page-title">Brand kits</h1>
          <p className="studio-page-sub">
            Logo and background music applied automatically when a production
            plan has branding enabled.
          </p>
        </div>
      </div>
      <SettingsSectionTabs active="brand-kits" />
      <BrandKitsList brandKits={brand_kits} planKey={usage.plan_key} />
    </div>
  );
}
