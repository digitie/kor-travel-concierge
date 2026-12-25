// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors

import { NextRequest } from "next/server";
import { afterEach, expect, it, vi } from "vitest";

import {
  getAiSearchSettings,
  MalformedResponseError,
  triggerDeepResearch,
  updateAiSearchSettings,
} from "./api";

const path = "/api/v1/settings/ai-search";
const settings = {
  model: "default",
  can_edit: false,
  models: [
    { id: "default", label: "기존 엔진", available: true },
    { id: "gpt-6-luna", label: "GPT", available: true },
    { id: "claude-haiku-5-5", label: "Claude", available: false },
  ],
};

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.resetModules();
});

it("모델 설정을 조회하고 선택한 모델만 저장하며 장소 조사 요청은 별개로 보낸다", async () => {
  const saved = { ...settings, model: "gpt-6-luna", can_edit: true };
  const send = vi.fn()
    .mockResolvedValueOnce(Response.json(settings))
    .mockResolvedValueOnce(Response.json(saved))
    .mockResolvedValueOnce(Response.json({ job_id: "17", state: "pending", place_id: 7 }));
  vi.stubGlobal("fetch", send);
  expect(await getAiSearchSettings()).toEqual(settings);
  expect(await updateAiSearchSettings(saved)).toEqual(saved);
  expect(send).toHaveBeenCalledTimes(2);
  expect(send).toHaveBeenNthCalledWith(1, path, { headers: { "Content-Type": "application/json" } });
  expect(send).toHaveBeenNthCalledWith(2, path, expect.objectContaining({
    method: "PUT", body: JSON.stringify({ model: saved.model }),
  }));
  const requestId = crypto.randomUUID();
  await triggerDeepResearch(7, requestId);
  expect(send).toHaveBeenNthCalledWith(3, "/api/v1/destinations/7/deep-research",
    expect.objectContaining({
      method: "POST", body: JSON.stringify({ max_sources: 8 }),
      headers: expect.objectContaining({ "Idempotency-Key": requestId }),
    }));
});

it.each([
  { can_edit: "false" },
  { model: "unknown" },
  { models: [{ ...settings.models[0], available: "false" }] },
])("잘못된 설정 응답은 편집에 사용하지 않는다 %j", async (invalid) => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ ...settings, ...invalid })));
  await expect(getAiSearchSettings()).rejects.toBeInstanceOf(MalformedResponseError);
});

vi.mock("./auth", async (original) => ({
  ...await original<typeof import("./auth")>(), requestHasSameOrigin: () => true, requestAdmin: vi.fn(),
}));

it.each(["GET", "PUT", "POST"] as const)("BFF %s는 세션과 서버의 소유자 정보만 사용한다", async (method) => {
  const { requestAdmin } = await import("./auth");
  const session = vi.mocked(requestAdmin);
  vi.stubEnv("BACKEND_ORIGIN", "http://127.0.0.1:1");
  vi.stubEnv("KTC_ADMIN_PROXY_SECRET", crypto.randomUUID());
  vi.stubEnv("BACKEND_API_KEY", "");
  const route = await import("@/app/api/v1/[...path]/route");
  const send = vi.fn().mockResolvedValue(Response.json({}, { status: 403 }));
  vi.stubGlobal("fetch", send);
  const requestId = crypto.randomUUID();
  const endpoint = method === "POST" ? "/api/v1/destinations/7/deep-research" : path;
  const call = () => route[method](new NextRequest("http://localhost" + endpoint, {
    method,
    headers: {
      "X-KTC-Actor": "forged", "X-KTC-Admin-Proxy-Secret": "forged", "X-API-Key": "forged",
      "X-KTC-Api-Key": "forged",
      "Idempotency-Key": requestId,
    },
    body: method === "GET" ? undefined : JSON.stringify(
      method === "PUT" ? { model: "default" } : { max_sources: 8 },
    ),
  }), { params: Promise.resolve({ path: endpoint.split("/").slice(3) }) });
  session.mockResolvedValue({ status: "invalid" });
  expect((await call()).status).toBe(401);
  expect(send).not.toHaveBeenCalled();
  session.mockResolvedValue({ status: "valid", actor: "fixture-owner", roles: "admin" });
  expect((await call()).status).toBe(403);
  const [url, init] = send.mock.calls[0];
  expect(String(url)).toBe("http://127.0.0.1:1" + endpoint);
  expect(init.headers.get("Idempotency-Key")).toBe(requestId);
  expect(init.method).toBe(method);
  expect(init.headers.get("X-KTC-Actor")).toBe("fixture-owner");
  expect(init.headers.get("X-KTC-Admin-Proxy-Secret") === process.env.KTC_ADMIN_PROXY_SECRET).toBe(true);
  expect(init.headers.has("X-API-Key")).toBe(false);
  expect(init.headers.has("X-KTC-Api-Key")).toBe(false);
});
