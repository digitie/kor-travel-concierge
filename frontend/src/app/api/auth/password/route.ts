import { sessionRoles } from "@/lib/admin-roles";
import type { NextRequest } from "next/server";
import { adminPasswordRotation, requestHasSameOrigin, requestSessionStatus } from "@/lib/auth";

export const runtime = "nodejs";

async function handle(request: NextRequest) {
  const authenticatedSession = (await requestSessionStatus(request)) === "valid";
  if (authenticatedSession && !sessionRoles()?.includes("admin")) {
    return Response.json({ error: "FORBIDDEN" }, { status: 403, headers: { "cache-control": "no-store" } });
  }
  return adminPasswordRotation().handle(
    request,
    authenticatedSession,
    requestHasSameOrigin(request),
  );
}

export { handle as GET, handle as POST };
