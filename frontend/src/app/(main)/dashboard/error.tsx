"use client";

import { Button } from "~/components/ui/button";

export default function DashboardError({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <section className="mx-auto max-w-2xl space-y-3 px-5 py-12 sm:px-8">
      <h1 className="font-display text-2xl font-semibold">
        Your dashboard could not load
      </h1>
      <p className="text-muted-foreground text-sm">
        Your projects and generations have not been changed. Try loading this
        page again.
      </p>
      <Button type="button" onClick={() => reset()}>
        Try again
      </Button>
    </section>
  );
}
