// @vitest-environment jsdom

import userEvent from "@testing-library/user-event";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";

import { OpsObservations } from "./OpsObservations";

it("개별 호출 첫 조회 실패는 오류만 표시하고 재시도 성공 후에만 빈 결과를 표시한다", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  let attempts = 0;
  vi.stubGlobal("fetch", async (path: string) => {
    if (path === "/api/auth/session") return Response.json({ revision: "admin-1" });
    if (path.endsWith("/capabilities")) return Response.json({ data: { capabilities: ["calls", "logs"], actions: [] } });
    const endpoint = path.split("?")[0];
    if (endpoint === "/api/v1/admin/ops/calls/outbound/records" && ++attempts === 1) {
      return new Response("내부 오류 원문", { status: 503 });
    }
    const data = endpoint.endsWith("/outbound") ? { targets: [], window_from: "2026-12-12T00:00:00Z", window_to: "2026-12-13T00:00:00Z" } : { items: [] };
    return Response.json({ data, meta: {} });
  });
  try {
    await act(async () => root.render(createElement(OpsObservations, {
      view: "calls", requestId: "", callId: "", runId: "", signature: "",
    })));
    const tab = [...host.querySelectorAll<HTMLElement>('[role="tab"]')]
      .find(node => node.textContent === "아웃바운드 호출");
    expect(tab).toBeDefined();
    await act(async () => userEvent.click(tab!));
    const alert = host.querySelector('[data-slot="ops-list-error"]');
    expect(alert?.textContent).toContain("호출 목록을 불러오지 못했습니다.");
    expect(host.textContent).not.toContain("내부 오류 원문");
    expect(host.textContent).not.toContain("조건에 맞는 호출이 없습니다.");
    await act(async () => alert!.querySelector("button")!.click());
    expect(attempts).toBe(2);
    expect(host.querySelector('[data-slot="ops-list-error"]')).toBeNull();
    expect(host.textContent).toContain("조건에 맞는 호출이 없습니다.");
  } finally {
    await act(async () => root.unmount());
    host.remove();
    vi.unstubAllGlobals();
  }
});

it("로그 권한 없는 조회자는 호출 집계만 읽고 상세 주소로 접근해도 기록을 요청하지 않는다", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const host = document.createElement("div");
  const root = createRoot(host);
  const requests: string[] = [];
  vi.stubGlobal("fetch", async (path: string) => {
    if (path === "/api/auth/session") return Response.json({ revision: "viewer" });
    if (path.endsWith("/capabilities")) return Response.json({ data: { capabilities: ["calls"], actions: [] } });
    requests.push(path);
    return Response.json({ data: {
      targets: [], window_from: "2026-12-12T00:00:00Z", window_to: "2026-12-13T00:00:00Z",
    }, meta: {} });
  });
  const render = (view: "calls" | "call") => act(async () => root.render(createElement(OpsObservations, {
    view, requestId: "", callId: "hidden", runId: "", signature: "",
  })));
  try {
    await render("calls");
    const tabs = [...host.querySelectorAll('[role="tab"]')].map(tab => tab.textContent);
    expect(tabs).toEqual(["상위 API별"]);
    await render("call");
    expect(host.textContent).toContain("조회할 권한이 없습니다");
    expect(requests).toEqual(["/api/v1/admin/ops/calls/outbound"]);
  } finally {
    await act(async () => root.unmount());
    vi.unstubAllGlobals();
  }
});
