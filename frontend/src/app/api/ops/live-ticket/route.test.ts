import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const admin = vi.hoisted(() => vi.fn());
vi.mock("@/lib/auth", async (original) => ({
  ...await original<typeof import("@/lib/auth")>(), requestAdmin: admin, requestHasSameOrigin: () => true,
}));

import { POST } from "./route";

const origin = "https://admin.example.test";
const backend = "http://backend.example.test";
function request() {
  return new NextRequest(origin + "/api/ops/live-ticket", {
    method: "POST",
    headers: { origin, "sec-fetch-site": "same-origin", "X-KTC-Actor": "forged", "X-API-Key": "forged", "X-KTC-Api-Key": "forged", "X-Ops-Scopes": "ops:logs" },
  });
}

describe("운영 콘솔 티켓의 서버 권한", () => {
  beforeEach(() => {
    admin.mockResolvedValue({ status: "valid", actor: "viewer", roles: "operator" });
    vi.stubEnv("KTC_ADMIN_PROXY_SECRET", "proxy-test-only");
    vi.stubEnv("KT_OPS_LIVE_TICKET_SECRET", "test-only-ticket-key-with-at-least-thirty-two-bytes");
    vi.stubEnv("KT_OPS_LIVE_ALLOWED_ORIGINS", origin);
    vi.stubEnv("BACKEND_ORIGIN", backend);
    vi.stubEnv("BACKEND_API_KEY", "");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it.each([false, true])("실제 API의 감사 권한만 서명한다 (%s)", async (audit) => {
    if (audit) vi.stubEnv("BACKEND_API_KEY", "unit-api-key");
    const scopes = audit ? ["ops:logs", "ops:read"] : ["ops:read"];
    const lookup = vi.fn<(url: string, init: RequestInit) => Promise<Response>>()
      .mockResolvedValue(Response.json({ scopes }));
    vi.stubGlobal("fetch", lookup);
    const response = await POST(request());
    expect(response.status).toBe(200);
    const [url, options] = lookup.mock.calls[0];
    expect(url).toBe(backend + "/api/v1/admin/ops/live/session");
    expect(options.redirect).toBe("error");
    const headers = new Headers(options.headers);
    expect(headers.get("X-KTC-Actor")).toBe("viewer");
    expect(headers.get("X-KTC-Roles")).toBe("operator");
    expect(headers.has("X-Ops-Scopes")).toBe(false);
    for (const name of ["X-API-Key", "X-KTC-Api-Key"]) expect(headers.get(name)).toBe(audit ? "unit-api-key" : null);
    const ticket = (await response.json()).data.ticket;
    const payload = JSON.parse(Buffer.from(ticket.split(".")[1], "base64url").toString());
    expect(payload.scopes).toEqual(scopes);
    expect(payload.sub).not.toContain("viewer");
  });

  it.each([["invalid", 401], ["password_change", 403], ["unavailable", 503]])("로그인하지 않은 요청(%s)은 백엔드에 묻지 않는다", async (status, code) => {
    admin.mockResolvedValue({ status });
    const lookup = vi.fn();
    vi.stubGlobal("fetch", lookup);
    expect((await POST(request())).status).toBe(code);
    expect(lookup).not.toHaveBeenCalled();
  });

  it.each([403, 503, 200])("권한 거부·조회 실패·읽기 범위 누락 시 티켓을 발급하지 않는다 (%s)", async status => {
    vi.stubGlobal("fetch", async () => Response.json({ scopes: ["ops:logs"] }, { status }));
    const response = await POST(request());
    expect(response.status).toBe(status === 503 ? 503 : 403);
    expect(await response.json()).not.toHaveProperty("data");
  });
});
