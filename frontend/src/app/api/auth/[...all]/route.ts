import { toNextJsHandler } from "better-auth/next-js";
import { auth } from "~/lib/auth";
import { withPasswordResetTokenLock } from "~/lib/password-reset-lock";
import { db } from "~/server/db";

const betterAuthHandler = toNextJsHandler(auth);

export const GET = betterAuthHandler.GET;

export async function POST(request: Request): Promise<Response> {
  const url = new URL(request.url);
  if (!url.pathname.endsWith("/reset-password")) {
    return betterAuthHandler.POST(request);
  }

  let token = url.searchParams.get("token");
  if (!token) {
    try {
      const body = (await request.clone().json()) as { token?: unknown };
      token = typeof body.token === "string" ? body.token : null;
    } catch {
      return betterAuthHandler.POST(request);
    }
  }
  if (!token) {
    return betterAuthHandler.POST(request);
  }

  return withPasswordResetTokenLock(
    db,
    token,
    () => betterAuthHandler.POST(request),
    () =>
      Response.json(
        { message: "Invalid or expired reset token" },
        { status: 400 },
      ),
  );
}
