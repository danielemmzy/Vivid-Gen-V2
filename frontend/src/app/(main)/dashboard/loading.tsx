import { Skeleton } from "~/components/ui/skeleton";

export default function DashboardLoading() {
  return (
    <div className="mx-auto max-w-[1440px] space-y-9 px-5 py-7 sm:px-8 sm:py-9">
      <p className="sr-only" role="status">
        Loading your dashboard
      </p>
      <section aria-busy="true" aria-label="Loading workspace">
        <Skeleton className="h-3 w-36" />
        <Skeleton className="mt-4 h-10 w-72 max-w-full" />
        <Skeleton className="mt-7 h-28 w-full rounded-2xl" />
      </section>

      <section
        aria-hidden="true"
        className="grid grid-cols-2 gap-2 sm:grid-cols-4 sm:gap-3"
      >
        {Array.from({ length: 4 }, (_, index) => (
          <Skeleton key={index} className="h-[68px] rounded-xl sm:h-[76px]" />
        ))}
      </section>

      <section
        aria-hidden="true"
        className="grid grid-cols-2 gap-2 sm:grid-cols-4 sm:gap-3"
      >
        {Array.from({ length: 4 }, (_, index) => (
          <Skeleton key={index} className="h-10 rounded-lg" />
        ))}
      </section>

      <section aria-hidden="true" className="grid gap-7 xl:grid-cols-2">
        {Array.from({ length: 2 }, (_, index) => (
          <div
            key={index}
            className="border-border bg-card space-y-4 rounded-xl border p-5"
          >
            <Skeleton className="h-5 w-40" />
            {Array.from({ length: 4 }, (_, row) => (
              <Skeleton key={row} className="h-12 w-full" />
            ))}
          </div>
        ))}
      </section>
    </div>
  );
}
