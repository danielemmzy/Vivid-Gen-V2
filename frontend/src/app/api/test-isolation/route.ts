import { NextResponse } from "next/server";

import { env } from "~/env";
import { db } from "~/server/db";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET() {
  if (process.env.VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED !== "true") {
    return new NextResponse(null, { status: 404 });
  }

  const instanceId = process.env.VIVIDGEN_TEST_INSTANCE_ID;
  const expectedInstanceId = process.env.VIVIDGEN_EXPECTED_TEST_INSTANCE_ID;
  const databaseUrl = process.env.DATABASE_URL;
  if (
    !instanceId ||
    instanceId !== expectedInstanceId ||
    !databaseUrl ||
    databaseUrl !== process.env.TEST_DATABASE_URL
  ) {
    return NextResponse.json({ isolated: false }, { status: 503 });
  }

  try {
    const identity = await db.$queryRaw<
      Array<{
        database: string;
        role: string;
        cluster: string | null;
        is_superuser: boolean;
      }>
    >`SELECT current_database() AS database, current_user AS role, current_setting('cluster_name', true) AS cluster, (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) AS is_superuser`;
    if (
      identity.length !== 1 ||
      identity[0]?.database !== "vividgen_p0_test" ||
      identity[0]?.role !== "vividgen_app" ||
      identity[0]?.cluster !== `vividgen-test-${instanceId}` ||
      identity[0]?.is_superuser !== false
    ) {
      return NextResponse.json({ isolated: false }, { status: 503 });
    }

    const apiOrigin = new URL(env.BACKEND_API_URL).origin;
    const backend = await fetch(`${apiOrigin}/__test/isolation`, {
      cache: "no-store",
      signal: AbortSignal.timeout(5_000),
    });
    if (!backend.ok) return NextResponse.json({ isolated: false }, { status: 503 });
    const backendIdentity = (await backend.json()) as { isolated?: boolean; instance_id?: string };
    if (!backendIdentity.isolated || backendIdentity.instance_id !== instanceId) {
      return NextResponse.json({ isolated: false }, { status: 503 });
    }

    return NextResponse.json({ isolated: true, instance_id: instanceId });
  } catch {
    return NextResponse.json({ isolated: false }, { status: 503 });
  }
}
