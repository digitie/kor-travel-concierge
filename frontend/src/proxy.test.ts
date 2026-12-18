// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({ session: "valid" as string }));
vi.mock("@/lib/auth", () => ({
  requestSessionStatus: async () => state.session,
  sanitizeLocalPath: (value: string | null) => value ?? "/",
}));

import { proxy } from "./proxy";

const request = (path: string) => new NextRequest(new URL(path, "http://127.0.0.1:13100"));

describe("proxy 세션 판정", () => {
  beforeEach(() => { state.session = "valid"; });

  it("설정 누락이면 화면 요청은 로그인으로 보내고 API는 503이다", async () => {
    state.session = "misconfigured";
    const page = await proxy(request("/settings?tab=keys"));
    expect(page.status).toBe(307);
    const location = new URL(page.headers.get("location")!);
    expect(location.pathname).toBe("/login");
    expect(location.searchParams.get("next")).toBe("/settings?tab=keys");
    const api = await proxy(request("/api/v1/settings"));
    expect(api.status).toBe(503);
  });

  it("상태 저장소 장애는 화면 요청도 로그인 이동 없이 503으로 재시도한다", async () => {
    state.session = "unavailable";
    const page = await proxy(request("/jobs"));
    expect(page.status).toBe(503);
    expect(page.headers.get("retry-after")).toBe("1");
  });
});
