import { DubbingForm } from "~/components/create/dubbing-form";
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { auth } from "~/lib/auth";

export default async function DubbingPage() {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");
  return (
    <div className="mx-auto max-w-2xl space-y-6 p-6">
      <div>
        <h1 className="font-display text-2xl font-semibold">Dubbing</h1>
        <p className="text-muted-foreground mt-1 text-sm">
          Translate a video into another language with lip-sync — this uses the
          same Video Translation engine as the Advanced tools tab.
        </p>
      </div>
      <DubbingForm key={session.user.id} ownerId={session.user.id} />
    </div>
  );
}
