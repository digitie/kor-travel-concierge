// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({ session: "valid" as string }));
vi.mock("@/lib/auth", async (load) => {
  const auth = await load<typeof import("@/lib/auth")>();
  return {
    ...auth,
    adminAuth: { ...auth.adminAuth, session: {
      ...auth.adminSession, readCookie: () => "cookie", verifyRequest: async () => ({ status: state.session }),
    } },
  };
});

import { proxy } from "./proxy";

const request = (path: string, init?: ConstructorParameters<typeof NextRequest>[1]) =>
  new NextRequest(new URL(path, "http://127.0.0.1:13100"), init);

describe("proxy 세션 판정", () => {
  beforeEach(() => { state.session = "valid"; });

  it("설정 누락이면 화면 요청은 로그인으로 보내고 API는 503이다. 쿠키는 지우지 않는다", async () => {
    state.session = "misconfigured";
    const page = await proxy(request("/settings?tab=keys"));
    expect(page.status).toBe(307);
    const location = new URL(page.headers.get("location")!);
    expect(location.pathname).toBe("/login");
    expect(location.searchParams.get("next")).toBe("/settings?tab=keys");
    expect(page.headers.get("set-cookie")).toBeNull();
    expect((await proxy(request("/api/v1/settings"))).status).toBe(503);
    // 로그인 화면은 그대로 열려 안내를 보인다.
    expect((await proxy(request("/login"))).headers.get("x-middleware-next")).toBe("1");
  });

  it.each(["/jobs", "/api/v1/settings"])("상태 저장소 장애의 %s는 로그인 이동 없이 503으로 재시도한다", async (path) => {
    state.session = "unavailable";
    const response = await proxy(request(path));
    expect(response.status).toBe(503);
    expect(response.headers.get("retry-after")).toBe("5");
    expect(response.headers.get("location")).toBeNull();
    expect(response.headers.get("set-cookie")).toBeNull();
  });

  it("로그인한 사람이 로그인 화면을 열면 가려던 앱 안 화면으로 보낸다", async () => {
    const inside = await proxy(request("/login?next=%2Fjobs%3Fstate%3Dfailed"));
    expect(new URL(inside.headers.get("location")!).pathname).toBe("/jobs");
    const outside = await proxy(request("/login?next=%2F%2Fevil.example"));
    // NextRequest는 127.0.0.1을 localhost로 적는다. 앱 밖으로 나가지 않는지만 본다.
    expect(outside.headers.get("location")).toBe("http://localhost:13100/");
  });

  it("세션이 없으면 화면은 로그인으로, API는 401이고 공개 경로와 다른 출처의 쓰기는 따로 본다", async () => {
    state.session = "invalid";
    expect(new URL((await proxy(request("/jobs"))).headers.get("location")!).pathname).toBe("/login");
    expect((await proxy(request("/api/v1/settings"))).status).toBe(401);
    for (const path of ["/api/auth/login", "/maplibre/worker.js", "/favicon.ico"]) {
      expect((await proxy(request(path))).headers.get("x-middleware-next")).toBe("1");
    }
    state.session = "valid";
    const cross = request("/api/v1/settings", { method: "POST", headers: { origin: "https://evil.example" } });
    expect((await proxy(cross)).status).toBe(403);
  });
});
