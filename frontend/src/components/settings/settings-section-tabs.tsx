import Link from "next/link";
import { Coins, FolderOpen, HardDrive, Palette, Users } from "lucide-react";

/**
 * Settings section row from the approved `studio_settings_*` frames. Each item
 * points at a real section that exists in this application; nothing is listed
 * that has no route or contract behind it.
 */
const SECTIONS = [
  { id: "storage", label: "Storage", href: "/storage", icon: HardDrive },
  { id: "brand-kits", label: "Brand kits", href: "/brand-kits", icon: Palette },
  { id: "billing", label: "Billing", href: "/credits", icon: Coins },
  { id: "projects", label: "Projects", href: "/projects", icon: FolderOpen },
  { id: "team", label: "Account", href: "/customer-portal", icon: Users },
] as const;

export type SettingsSection = (typeof SECTIONS)[number]["id"];

export function SettingsSectionTabs({ active }: { active: SettingsSection }) {
  return (
    <nav aria-label="Settings sections" className="studio-settings-tabs">
      {SECTIONS.map(({ id, label, href, icon: Icon }) => (
        <Link
          key={id}
          href={href}
          aria-current={id === active ? "page" : undefined}
          className={`studio-settings-tab${id === active ? " is-active" : ""}`}
        >
          {id === active ? (
            <span className="studio-settings-dot" aria-hidden="true" />
          ) : (
            <Icon aria-hidden="true" className="size-4" />
          )}
          {label}
        </Link>
      ))}
    </nav>
  );
}
