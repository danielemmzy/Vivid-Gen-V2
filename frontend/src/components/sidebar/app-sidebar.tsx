import { headers } from "next/headers";
import { auth } from "~/lib/auth";
import { db } from "~/server/db";
import { UserButton } from "@daveyplate/better-auth-ui";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
} from "../ui/sidebar";
import SidebarMenuItems from "./sidebar-menu-items";
import { Credits } from "./credits";

import Upgrade from "./upgrade";
import { User } from "lucide-react";

export async function AppSidebar() {
  const session = await auth.api.getSession({ headers: await headers() });
  let showOperations = false;
  if (session) {
    try {
      const user = await db.user.findUnique({
        where: { id: session.user.id },
        select: { role: true },
      });
      showOperations = ["admin", "support", "operator"].includes(
        user?.role ?? "",
      );
    } catch {
      // Navigation stays available if the optional admin-role lookup fails.
    }
  }

  return (
    <Sidebar>
      <SidebarHeader className="mt-2 mb-2 px-2">
        <p className="font-display text-2xl font-semibold tracking-tight uppercase">
          Vivid Gen
        </p>
      </SidebarHeader>
      <SidebarContent>
        <SidebarMenuItems showAdmin={showOperations} />
      </SidebarContent>
      <SidebarFooter>
        <div className="mb-2 flex w-full items-center justify-center gap-1 text-xs">
          <Credits />
          <Upgrade />
        </div>
        <UserButton
          variant="outline"
          size="default"
          additionalLinks={[
            {
              label: "Customer Portal",
              href: "/customer-portal",
              icon: <User />,
            },
          ]}
        />
      </SidebarFooter>
    </Sidebar>
  );
}
