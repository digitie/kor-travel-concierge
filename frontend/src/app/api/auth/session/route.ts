import { hash } from "node:crypto";

import type { NextRequest } from "next/server";

import { requestSessionStatus, SESSION_COOKIE_NAME } from "@/lib/auth";

export async function GET(request: NextRequest) {
  const headers = { "Cache-Control": "private, no-store" };
  const status = await requestSessionStatus(request);
  const value = request.cookies.get(SESSION_COOKIE_NAME)?.value;
  if (status === "misconfigured" || status === "unavailable") return new Response(null, { status: 503, headers });
  if (status === "password_change") return new Response(null, { status: 403, headers });
  if (status !== "valid" || !value) return new Response(null, { status: 401, headers });
  const revision = hash("sha256", "concierge-ops:" + value, "hex");
  return Response.json({ revision }, { headers });
}
