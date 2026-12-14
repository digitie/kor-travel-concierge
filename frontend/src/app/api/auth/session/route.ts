import { createHash } from "node:crypto";

import type { NextRequest } from "next/server";

import { requestSessionStatus, SESSION_COOKIE_NAME } from "@/lib/auth";

export async function GET(request: NextRequest) {
  const headers = { "Cache-Control": "private, no-store" };
  const status = await requestSessionStatus(request);
  const value = request.cookies.get(SESSION_COOKIE_NAME)?.value;
  if (status !== "valid" || !value) {
    return new Response(null, { status: status === "unavailable" ? 503 : 401, headers });
  }
  const revision = createHash("sha256").update("concierge-ops:").update(value).digest("hex");
  return Response.json({ revision }, { headers });
}
