"use client";

import { RefreshCw } from "lucide-react";
import { useRouter } from "next/navigation";
import { useTransition } from "react";
import { Button } from "~/components/ui/button";

export function DashboardRefreshButton({
  label = "Try again",
  variant = "outline",
}: {
  label?: string;
  variant?: "default" | "outline" | "secondary" | "ghost" | "link";
}) {
  const router = useRouter();
  const [isPending, startTransition] = useTransition();

  return (
    <Button
      type="button"
      size="sm"
      variant={variant}
      disabled={isPending}
      onClick={() => startTransition(() => router.refresh())}
    >
      <RefreshCw
        aria-hidden="true"
        className={isPending ? "animate-spin" : ""}
      />
      {isPending ? "Refreshing…" : label}
    </Button>
  );
}
