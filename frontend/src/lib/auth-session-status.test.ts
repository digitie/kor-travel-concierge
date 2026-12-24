import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
const requestAdmin = vi.hoisted(() => vi.fn());
vi.mock("@/lib/auth", async (original) => ({ ...await original<typeof import("@/lib/auth")>(), requestAdmin }));
import { POST as bff } from "@/app/api/v1/[...path]/route";
beforeEach(() => { vi.clearAllMocks(); vi.stubGlobal("fetch", vi.fn()); });
afterEach(() => vi.unstubAllGlobals());
it.each(["unavailable", "misconfigured"])("BFF 상태 장애(%s)는 body·upstream·key 주입 전에 503으로 거절한다", async (status) => {
  requestAdmin.mockResolvedValue({ status });
  const request = new NextRequest("http://localhost/api/v1/settings", { method: "POST", body: "{}" });
  const body = vi.spyOn(request, "arrayBuffer");
  const response = await bff(request, { params: Promise.resolve({ path: ["settings"] }) });
  expect(response.status).toBe(503); expect(body).not.toHaveBeenCalled(); expect(fetch).not.toHaveBeenCalled();
  expect(response.headers.get("set-cookie")).toBeNull();
});
it("잘못된 세션의 BFF는 계속 401로 거절한다", async () => {
  requestAdmin.mockResolvedValue({ status: "invalid" });
  const response = await bff(new NextRequest("http://localhost/api/v1/settings"), { params: Promise.resolve({ path: ["settings"] }) });
  expect(response.status).toBe(401); expect(fetch).not.toHaveBeenCalled();
});
it("임시 비밀번호를 바꾸지 않은 계정은 API를 쓰지 못한다", async () => {
  requestAdmin.mockResolvedValue({ status: "password_change" });
  const response = await bff(new NextRequest("http://localhost/api/v1/settings"), { params: Promise.resolve({ path: ["settings"] }) });
  expect(response.status).toBe(403); expect(await response.json()).toEqual({ error: "PASSWORD_CHANGE_REQUIRED" });
  expect(fetch).not.toHaveBeenCalled();
});
