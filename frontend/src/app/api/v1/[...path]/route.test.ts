import { NextRequest } from "next/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

vi.mock("@/lib/auth", async (original) => ({
  ...await original<typeof import("@/lib/auth")>(),
  requestAdmin: vi.fn(async () => ({ status: "valid", actor: "unit-admin", roles: "operator" })),
  requestHasSameOrigin: (request: Request) => request.headers.get("origin") === "http://localhost",
}));

import { DELETE, GET, PATCH, POST, PUT } from "./route";

const backend = "http://backend.example.test:8000";
const context = (path: string[]) => ({ params: Promise.resolve({ path }) });

beforeEach(() => {
  vi.stubEnv("BACKEND_ORIGIN", backend);
  vi.stubEnv("BACKEND_API_KEY", "unit-api-key");
  vi.stubEnv("KTC_ADMIN_PROXY_SECRET", "unit-proxy-secret");
});
afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

it("내부 /api/v1/ 경로로 보내고 브라우저 요청 ID·위조 헤더 대신 서버 값을 붙인다", async () => {
  const send = vi.fn<(url: URL, init: RequestInit) => Promise<Response>>()
    .mockResolvedValue(new Response("{}", { status: 200, headers: { "content-type": "application/json", "x-request-id": "srv" } }));
  vi.stubGlobal("fetch", send);
  const browserId = "browser-supplied-request-id";
  const response = await GET(new NextRequest("http://localhost/api/v1/destinations/7?limit=2", {
    headers: {
      "X-Request-ID": browserId, "X-KTC-Actor": "forged", "X-KTC-Roles": "admin", "X-KTC-Admin-Proxy-Secret": "forged",
      "X-API-Key": "forged", "X-KTC-Api-Key": "forged", Cookie: "ktc_ui_session=unit", Accept: "application/json",
    },
  }), context(["destinations", "7"]));
  expect(response.status).toBe(200);
  const [url, init] = send.mock.calls[0]!;
  expect(String(url)).toBe(`${backend}/api/v1/destinations/7?limit=2`);
  const headers = new Headers(init.headers);
  expect(headers.get("x-request-id")).toMatch(/^[0-9a-f-]{36}$/);
  expect(headers.get("x-request-id")).not.toBe(browserId);
  expect(headers.get("x-ktc-actor")).toBe("unit-admin");
  expect(headers.get("x-ktc-roles")).toBe("operator");
  expect(headers.get("x-ktc-admin-proxy-secret")).toBe("unit-proxy-secret");
  expect(headers.get("x-api-key")).toBe("unit-api-key");
  expect(headers.get("x-ktc-api-key")).toBe("unit-api-key");
  expect(headers.has("cookie")).toBe(false);
  expect(headers.get("accept")).toBe("application/json");
  expect(init.redirect).toBe("manual");
});

it("프록시 비밀이 없으면 행위자 헤더를 붙이지 않는다", async () => {
  vi.stubEnv("KTC_ADMIN_PROXY_SECRET", "");
  vi.stubEnv("BACKEND_API_KEY", "");
  const send = vi.fn<(url: URL, init: RequestInit) => Promise<Response>>().mockResolvedValue(new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", send);
  await GET(new NextRequest("http://localhost/api/v1/settings"), context(["settings"]));
  const headers = new Headers(send.mock.calls[0]![1].headers);
  expect(headers.has("x-ktc-actor")).toBe(false);
  expect(headers.has("x-ktc-admin-proxy-secret")).toBe(false);
  expect(headers.has("x-api-key")).toBe(false);
  expect(headers.has("x-ktc-api-key")).toBe(false);
});

it("Dagster 원본 링크(Link)와 생성 응답 Location을 브라우저 경로로 전달한다", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", {
    status: 201,
    headers: { link: '<https://dagster.example.test/runs/1>; rel="alternate"', location: `${backend}/api/v1/runs/9`, "set-cookie": "x=1" },
  })));
  const response = await POST(new NextRequest("http://localhost/api/v1/runs", { method: "POST", body: "{}", headers: { Origin: "http://localhost" } }), context(["runs"]));
  expect(response.status).toBe(201);
  expect(response.headers.get("link")).toBe('<https://dagster.example.test/runs/1>; rel="alternate"');
  expect(response.headers.get("location")).toBe("/api/v1/runs/9");
  expect(response.headers.get("set-cookie")).toBeNull();
});

it.each([
  ["POST", POST], ["PUT", PUT], ["PATCH", PATCH], ["DELETE", DELETE],
] as const)("%s 요청을 확인한 뒤 전달한다", async (method, handler) => {
  const send = vi.fn(async () => new Response("{}", { status: 200 }));
  vi.stubGlobal("fetch", send);
  const call = (headers: Record<string, string>) =>
    handler(new NextRequest("http://localhost/api/v1/settings", { method, headers }), context(["settings"]));
  for (const headers of [{}, { Origin: "https://other.example.test" }] as Record<string, string>[]) {
    const response = await call(headers);
    expect(response.status).toBe(403);
    expect(await response.json()).toEqual({ error: "INVALID_ORIGIN" });
  }
  expect(send).not.toHaveBeenCalled();
  expect((await call({ Origin: "http://localhost" })).status).toBe(200);
  expect(send).toHaveBeenCalledTimes(1);
});

it("경로 탈출 segment는 내부 API로 보내지 않는다", async () => {
  const send = vi.fn(); vi.stubGlobal("fetch", send);
  const response = await GET(new NextRequest("http://localhost/api/v1/x"), context(["..", "admin"]));
  expect(response.status).toBe(400);
  expect(send).not.toHaveBeenCalled();
});

it.each([
  ["읽기 전용", ["admin", "auth-events"], 403],
  ["앞 segment의 `%`", ["%76ideos", "a"], 400],
  ["뒤 segment의 `%`", ["videos", "a%2Db"], 400],
  ["영상 ID", ["videos", "dQw4w9WgXcQ", "transcript"], 200],
  ["한글과 콜론", ["videos", "제주:1", "transcript"], 200],
] as const)("쓰기 요청의 경로를 확인한다: %s", async (_name, path, status) => {
  const send = vi.fn(async () => new Response("{}", { status: 200 }));
  vi.stubGlobal("fetch", send);
  const response = await POST(
    new NextRequest("http://localhost/api/v1/x", { method: "POST", headers: { Origin: "http://localhost" } }), context([...path]),
  );
  expect(response.status).toBe(status);
  expect(send).toHaveBeenCalledTimes(status === 200 ? 1 : 0);
});

it("브라우저가 끊은 요청은 499로 흡수한다", async () => {
  const controller = new AbortController();
  vi.stubGlobal("fetch", vi.fn((_url: URL, init: RequestInit) => new Promise((_resolve, reject) => {
    init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")), { once: true });
  })));
  const pending = GET(new NextRequest("http://localhost/api/v1/search", { signal: controller.signal }), context(["search"]));
  await new Promise(resolve => setTimeout(resolve, 0));
  controller.abort();
  expect((await pending).status).toBe(499);
});
