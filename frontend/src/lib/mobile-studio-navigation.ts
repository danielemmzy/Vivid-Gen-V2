export interface MobileStudioNavigationItem {
  label: "Generations" | "Create" | "Projects" | "Storage";
  href: string;
  active: boolean;
}

const destinations = [
  { label: "Generations", href: "/generations" },
  { label: "Create", href: "/create" },
  { label: "Projects", href: "/projects" },
  { label: "Storage", href: "/storage" },
] as const;

export function mobileStudioNavigation(
  pathname: string,
): MobileStudioNavigationItem[] {
  return destinations.map((destination) => ({
    ...destination,
    active:
      pathname === destination.href ||
      (destination.href !== "/create" &&
        pathname.startsWith(`${destination.href}/`)) ||
      (destination.href === "/create" && pathname.startsWith("/create/")),
  }));
}
