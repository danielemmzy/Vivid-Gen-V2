import { Skeleton } from "~/components/ui/skeleton";

export default function ProjectsLoading() {
  return (
    <div className="mx-auto w-full max-w-7xl space-y-7 px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
      <p className="sr-only" role="status">
        Loading your projects
      </p>
      <section aria-busy="true" aria-label="Loading projects">
        <Skeleton className="h-3 w-44" />
        <Skeleton className="mt-3 h-10 w-64 max-w-full" />
        <Skeleton className="mt-3 h-4 w-full max-w-xl" />
      </section>
      <section aria-hidden="true" className="flex flex-col gap-3 sm:flex-row">
        <Skeleton className="h-11 flex-1 rounded-lg" />
        <Skeleton className="h-11 w-full rounded-lg sm:w-44" />
        <Skeleton className="h-11 w-full rounded-lg sm:w-24" />
      </section>
      <section
        aria-hidden="true"
        className="grid gap-3 md:grid-cols-2 xl:grid-cols-3"
      >
        {Array.from({ length: 6 }, (_, index) => (
          <Skeleton key={index} className="h-40 rounded-xl" />
        ))}
      </section>
    </div>
  );
}
