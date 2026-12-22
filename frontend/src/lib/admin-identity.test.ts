// @vitest-environment jsdom
// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
import { hasAdminRole } from "@kor-travel/ui/admin-identity";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, createElement, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";

import { ADMIN_IDENTITY_KEY, useAdminIdentity, type AdminSessionIdentity } from "./admin-identity";

let latest: AdminSessionIdentity | undefined;
const record = (value: AdminSessionIdentity) => { latest = value; };
function Probe({ onValue }: { onValue: (value: AdminSessionIdentity) => void }) {
  const identity = useAdminIdentity();
  useEffect(() => onValue(identity));
  return null;
}

let cleanup: () => void = () => undefined;
afterEach(async () => {
  await act(async () => cleanup());
  vi.unstubAllGlobals();
  latest = undefined;
});

async function mount(fetchImpl: () => Promise<Response>) {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("fetch", vi.fn(fetchImpl));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const host = document.createElement("div");
  const root = createRoot(host);
  cleanup = () => { root.unmount(); client.clear(); };
  await act(async () => root.render(createElement(QueryClientProvider, { client }, createElement(Probe, { onValue: record }))));
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
  return client;
}

it("다시 받다 실패해도 이미 확인한 admin 역할을 유지한다", async () => {
  let fail = false;
  const client = await mount(async () => fail
    ? Response.json({ detail: "일시 장애" }, { status: 503 })
    : Response.json({ actor: "ops", roles: ["viewer", "operator", "admin"] }));
  expect(hasAdminRole(latest!.roles, "admin")).toBe(true);
  fail = true;
  await act(async () => { await client.refetchQueries({ queryKey: ADMIN_IDENTITY_KEY }); });
  expect(latest!.unavailable).toBe(false);
  expect(hasAdminRole(latest!.roles, "admin")).toBe(true);
});

it("한 번도 받지 못하고 실패하면 역할 없음이고 unavailable이다", async () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
  await mount(async () => Response.json({ detail: "일시 장애" }, { status: 503 }));
  expect(latest!.unavailable).toBe(true);
  expect(latest!.roles.status).toBe("pending");
  expect(warn.mock.calls.map(String)).toEqual([]); // 조회 실패는 형식 오류 경고로 세지 않는다
  warn.mockRestore();
});

it("관리자 조회 뒤 비JSON 성공은 이전 역할을 보존하지 않는다", async () => {
  let malformed = false;
  const client = await mount(async () => malformed
    ? new Response("<html>invalid</html>")
    : Response.json({ actor: "ops", roles: ["admin"] }));
  expect(hasAdminRole(latest!.roles, "admin")).toBe(true);
  malformed = true;
  await act(async () => {
    await client.refetchQueries({ queryKey: ADMIN_IDENTITY_KEY });
    await new Promise(resolve => setTimeout(resolve, 0));
  });
  expect(latest!.roles.status).toBe("malformed");
  expect(hasAdminRole(latest!.roles, "admin")).toBe(false);
});
