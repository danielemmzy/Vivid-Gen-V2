"use client";

import { Film, FolderKanban, HardDrive, Sparkles } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { mobileStudioNavigation } from "~/lib/mobile-studio-navigation";

const icons = {
  Generations: Film,
  Create: Sparkles,
  Projects: FolderKanban,
  Storage: HardDrive,
};

export function MobileStudioNavigation() {
  const pathname = usePathname();
  const items = mobileStudioNavigation(pathname);

  return (
    <nav
      aria-label="Studio navigation"
      className="border-border bg-background/95 fixed inset-x-0 bottom-0 z-40 border-t pb-[env(safe-area-inset-bottom)] backdrop-blur-md md:hidden"
    >
      <ul className="mx-auto grid h-16 max-w-lg grid-cols-4 items-center px-2">
        {items.map(({ label, href, active }) => {
          const Icon = icons[label];
          return (
            <li key={href} className="h-full">
              <Link
                href={href}
                aria-current={active ? "page" : undefined}
                className={`focus-visible:ring-ring mx-auto flex h-full min-h-11 min-w-11 flex-col items-center justify-center gap-1 rounded-md px-2 text-[11px] font-medium transition-colors focus-visible:ring-2 focus-visible:outline-none ${active ? "text-primary" : "text-muted-foreground hover:text-foreground"}`}
              >
                <Icon aria-hidden="true" className="size-5" />
                <span>{label}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
