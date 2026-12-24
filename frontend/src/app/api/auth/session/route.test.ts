import { createHash } from "node:crypto";
import { NextRequest } from "next/server";
import { expect, it, vi } from "vitest";

import { requestSessionStatus } from "@/lib/auth";
import { GET } from "./route";

vi.mock("@/lib/auth", () => ({
  SESSION_COOKIE_NAME: "test_session",
  requestSessionStatus: vi.fn(),
}));

function request(value?: string) {
  return new NextRequest("https://admin.invalid/api/auth/session", {
    headers: value ? { cookie: "test_session=" + value } : {},
  });
}

it("세션을 검증하고 기존 형식의 비교값만 반환하며 같은 계정의 재로그인을 구분한다", async () => {
  vi.mocked(requestSessionStatus).mockResolvedValue("valid");
  const first = request("sample-one");
  const response = await GET(first);
  expect(requestSessionStatus).toHaveBeenCalledWith(first);
  expect(response.headers.get("cache-control")).toBe("private, no-store");
  const revision = createHash("sha256").update("concierge-ops:sample-one").digest("hex");
  expect(await response.json()).toEqual({ revision });
  expect(await (await GET(request("sample-one"))).json()).toEqual({ revision });
  expect((await (await GET(request("sample-two"))).json()).revision).not.toBe(revision);
});

it.each([
  ["invalid", "sample", 401],
  ["password_change", "sample", 403],
  ["unavailable", "sample", 503],
  ["misconfigured", "sample", 503],
  ["valid", undefined, 401],
] as const)("세션 검증 실패 시 비교값을 노출하지 않는다 (%s)", async (status, value, code) => {
  vi.mocked(requestSessionStatus).mockResolvedValue(status);
  const response = await GET(request(value));
  expect(response.status).toBe(code);
  expect(response.headers.get("cache-control")).toBe("private, no-store");
  expect(await response.text()).toBe("");
});
