"use client";

import { Button } from "~/components/ui/button";

export default function ProjectsError({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <section
      className="mx-auto max-w-2xl space-y-3 px-5 py-12 sm:px-8"
      role="alert"
    >
      <h1 className="font-display text-2xl font-semibold">
        Your projects could not load
      </h1>
      <p className="text-muted-foreground text-sm">
        Your projects have not been changed. Try loading this page again.
      </p>
      <Button className="min-h-11" onClick={() => reset()}>
        Try again
      </Button>
    </section>
  );
}
