"use client";

import { useRouter } from "next/navigation";
import { Button } from "~/components/ui/button";

export function ProjectsLoadError() {
  const router = useRouter();

  return (
    <div
      className="rounded-xl border border-dashed px-5 py-12 text-center"
      role="alert"
    >
      <p className="text-base font-medium">Projects are unavailable</p>
      <p className="text-muted-foreground mx-auto mt-2 max-w-md text-sm">
        We couldn’t load your projects right now. Your projects have not been
        changed.
      </p>
      <Button className="mt-5 min-h-11" onClick={() => router.refresh()}>
        Try again
      </Button>
    </div>
  );
}
