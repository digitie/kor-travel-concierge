// @vitest-environment jsdom
// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors

import { QueryClient } from "@tanstack/react-query";
import { act, createElement, type AnchorHTMLAttributes } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({
  pathname: "/jobs/one", replace: vi.fn(), refresh: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => state.pathname,
  useRouter: () => ({ replace: state.replace, refresh: state.refresh }),
}));
vi.mock("next/link", () => ({
  default: ({ children, ...props }: AnchorHTMLAttributes<HTMLAnchorElement>) => createElement("a", props, children),
}));
vi.mock("@tanstack/react-query", async (original) => ({
  ...await original<typeof import("@tanstack/react-query")>(),
  useQueryClient: () => client,
}));
// 계정·역할 조회(`/api/v1/admin/me`)는 fetch 순서 단언과 섞이지 않도록 고정값으로 둔다.
const identity = vi.hoisted(() => ({ body: { actor: "ops-admin", roles: ["viewer", "operator"] } as unknown, refetch: vi.fn() }));
vi.mock("@/lib/admin-identity", async () => {
  const { parseAdminIdentity } = await import("@kor-travel/ui/admin-identity");
  return {
    useAdminIdentity: () => ({
      actor: "ops-admin", roles: parseAdminIdentity(identity.body), unavailable: false, refetch: identity.refetch, isFetching: false,
    }),
  };
});
vi.mock("@/components/JobStatusLink", () => ({
  JobStatusLink: () => createElement("a", { href: "/jobs", "data-testid": "job-observer" }, "작업 상태"),
}));

import { AdminPageTitle } from "@kor-travel/ui/admin-shell";

import { session } from "@/lib/ops-read";
import { AppShell } from "./AppShell";
import { OpsAccess } from "./OpsAccess";

const all = ["dagster", "failures", "calls", "resources", "logs"];
const capabilities = (names: string[]) => Response.json({ data: { capabilities: names, actions: [] } });

const links = () => [...host.querySelectorAll('[data-slot="app-menu-link"]')].map(a => a.getAttribute("href"));

let client: QueryClient;
let root: Root;
let host: HTMLDivElement;
let desktop = true;
const storageKey = "kor-travel-concierge:sidebar-collapsed";

// 레이아웃처럼 같은 AppShell을 유지하고 children(페이지)만 바꿔 다시 그린다.
async function render(body = "기존 본문") {
  await act(async () => root.render(createElement(AppShell, null,
    createElement(AdminPageTitle, {
      description: "진행 중인 수집",
      actions: createElement("button", { type: "button" }, "새로고침"),
    }),
    createElement("p", null, body),
  )));
}

async function click(button: Element | null) {
  expect(button).not.toBeNull();
  await act(async () => {
    (button as HTMLElement).click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  client = new QueryClient();
  vi.spyOn(client, "clear");
  localStorage.clear();
  desktop = true;
  state.pathname = "/jobs/one";
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("fetch", vi.fn(async (url: string) =>
    url === "/api/auth/logout" ? Response.json({ ok: true }) : capabilities(all)));
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => setTimeout(() => callback(0), 0));
  vi.stubGlobal("cancelAnimationFrame", clearTimeout);
  vi.stubGlobal("matchMedia", vi.fn((query: string) => ({
    matches: query.includes("min-width") && desktop, media: query, onchange: null,
    addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {}, dispatchEvent: () => true,
  })));
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

describe("Common AdminShell 이관", () => {
  it("단일 제목/본문/동작과 공용 경로·중첩 작업 활성 판정을 유지한다", async () => {
    await render();
    expect([...document.querySelectorAll("h1")].map((node) => node.textContent)).toEqual(["수집 파이프라인 - 작업 상세"]);
    expect(document.querySelector('[data-slot="admin-shell-description"]')?.textContent).toBe("진행 중인 수집");
    expect(document.querySelectorAll('[data-slot="admin-shell-header"]')).toHaveLength(1);
    expect(document.getElementById("main-content")?.textContent).toBe("기존 본문");
    expect(document.getElementById("main-content")?.tabIndex).toBe(-1);
    expect([...document.querySelectorAll('button')].some((node) => node.textContent === "새로고침")).toBe(true);
    const links = [...document.querySelectorAll('[data-slot="app-menu-link"]')];
    expect(links.map((node) => node.getAttribute("href"))).toEqual([
      "/", "/review", "/ops/overview", "/ops?view=dagster", "/ops?view=failures", "/ops?view=schedules",
      "/ops/resources", "/collect", "/jobs", "/ops?view=calls", "/ops", "/status", "/settings", "/api-test", "/settings/audit", "/settings/credentials",
    ]);
    // 공용 메뉴 순서(홈 → 도메인 → 수집 파이프라인 → 모니터링 → 시스템)와 시스템 표준 이름.
    expect([...document.querySelectorAll('[data-slot="admin-shell-rail"] [data-slot="app-menu-group-label"]')]
      .map(node => node.textContent)).toEqual(["검수", "수집 파이프라인", "모니터링", "시스템", "보안·감사"]);
    expect(document.querySelector('[data-slot="admin-shell-rail"] a[href="/api-test"]')?.textContent).toContain("API 점검");
    expect(document.querySelector('a[href="/status"]')?.textContent).toContain("시스템 상태");
    expect(links.filter((node) => node.getAttribute("aria-current") === "page").map((node) => node.getAttribute("href"))).toEqual(["/jobs"]);
  });

  it("공용 brand rail과 rail 하단 계정·권한 표시를 쓴다", async () => {
    await render();
    const rail = document.querySelector('[data-slot="admin-shell-rail"]');
    expect(rail?.getAttribute("data-tone")).toBe("brand");
    expect(rail?.classList.contains("concierge-common-rail")).toBe(false);
    const who = rail?.querySelector('[data-slot="admin-identity"]');
    expect(who?.querySelector('[data-slot="admin-identity-name"]')?.textContent).toBe("ops-admin");
    expect(who?.querySelector('[data-slot="admin-identity-roles"]')?.textContent).toBe("권한: 조회자, 운영자");
    // 계정 표시는 로그아웃 위에 둔다(공용 AC-6).
    const logout = rail?.querySelector('[data-slot="admin-logout-button"]');
    expect(who && logout && (who.compareDocumentPosition(logout) & Node.DOCUMENT_POSITION_FOLLOWING)).toBeTruthy();
  });

  it("identity 응답의 역할 형식이 틀리면 셸은 두고 권한 확인 불가와 다시 시도 안내를 보인다(AC-17)", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    identity.body = { actor: "ops-admin" };
    try {
      await render();
      const who = document.querySelector('[data-slot="admin-shell-rail"] [data-slot="admin-identity"]');
      expect(who?.querySelector('[data-slot="admin-identity-roles"]')?.textContent).toContain("권한 확인 불가");
      const notice = document.querySelector('[data-testid="concierge-admin-roles-notice"]');
      expect(notice?.getAttribute("role")).toBe("alert");
      expect(document.getElementById("main-content")?.textContent).toContain("기존 본문");
      await act(async () => notice?.querySelector("button")?.click());
      expect(identity.refetch).toHaveBeenCalledTimes(1);
    } finally {
      identity.body = { actor: "ops-admin", roles: ["viewer", "operator"] };
      warn.mockRestore();
    }
  });

  it("기존 숫자형 접힘 저장값을 읽고 같은 키/형식으로 토글한다", async () => {
    localStorage.setItem(storageKey, "1");
    await render();
    const expand = document.querySelector('button[aria-label="좌측 메뉴 펼치기"]');
    expect(expand?.getAttribute("aria-expanded")).toBe("false");
    const brand = host.querySelector('[data-slot="admin-brand-link"]');
    expect(brand?.textContent).toBe("tca");
    expect(brand?.getAttribute("href")).toBe("/");
    expect(brand?.getAttribute("aria-label")).toBe("tca — Travel Concierge Admin UI");
    expect(host.querySelector('[data-slot="admin-logout-button"]')?.getAttribute("title")).toBe("로그아웃");
    await click(expand);
    expect(host.querySelector('[data-slot="admin-brand-link"]')?.textContent).toBe("Travel Concierge");
    expect(localStorage.getItem(storageKey)).toBe("0");
    expect(document.querySelector('button[aria-label="좌측 메뉴 접기"]')?.getAttribute("aria-expanded")).toBe("true");
  });

  it("모바일 drawer가 이동 시 닫히고 작업 큐 observer를 복제하지 않는다", async () => {
    desktop = false;
    await render();
    await click(document.querySelector('button[aria-label="메뉴 열기"]'));
    const dialog = document.querySelector('[role="dialog"]');
    expect(dialog).not.toBeNull();
    expect(dialog?.contains(document.activeElement)).toBe(true);
    expect(document.querySelectorAll('[data-testid="job-observer"]')).toHaveLength(1);
    expect(dialog?.querySelector('a[href="/review"]')).not.toBeNull();
    expect(dialog?.querySelector('[data-slot="admin-brand-link"]')?.textContent).toBe("Travel Concierge");
    expect(dialog?.querySelector('[data-slot="admin-logout-button"]')?.textContent).toBe("로그아웃");
    state.pathname = "/settings";
    await render("설정 본문");
    expect(document.querySelector('[role="dialog"]')).toBeNull();
  });

  it("레이아웃 셸은 이동 사이에 유지되고 drawer 이동 뒤 본문으로 포커스를 보낸다", async () => {
    desktop = false;
    await render();
    const shell = document.querySelector('[data-slot="admin-shell"]');
    const main = document.getElementById("main-content");
    // jsdom은 링크 이동을 구현하지 않으므로 기본 동작만 막는다(next/link도 기본 동작을 막는다).
    document.addEventListener("click", (event) => event.preventDefault(), { once: true });
    await click(document.querySelector('button[aria-label="메뉴 열기"]'));
    await click(document.querySelector('[role="dialog"] a[href="/settings"]'));
    state.pathname = "/settings";
    await render("설정 본문");
    await act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    expect(document.querySelector('[data-slot="admin-shell"]')).toBe(shell);
    expect(document.getElementById("main-content")).toBe(main);
    expect(document.activeElement).toBe(main);
    expect(main?.textContent).toBe("설정 본문");
    expect(document.querySelector("h1")?.textContent).toBe("시스템 - 설정");
  });

  it("경로가 정한 viewport 고정·본문 배치를 바꾸고 페이지 설명은 이동 시 지운다", async () => {
    state.pathname = "/review";
    await render();
    const shell = document.querySelector('[data-slot="admin-shell"]');
    expect(shell?.classList.contains("concierge-viewport-locked")).toBe(true);
    expect(document.getElementById("main-content")?.className).toContain("p-0");
    state.pathname = "/settings";
    await act(async () => root.render(createElement(AppShell, null, createElement("p", null, "설정 본문"))));
    expect(shell?.classList.contains("concierge-viewport-locked")).toBe(false);
    expect(document.getElementById("main-content")?.className).not.toContain("p-0");
    expect(document.querySelector('[data-slot="admin-shell-description"]')).toBeNull();
    expect(document.querySelector("h1")?.textContent).toBe("시스템 - 설정");
  });

  it("drawer 로그아웃도 기존POST·query정리·로그인 이동/refresh를 실행한다", async () => {
    desktop = false;
    await render();
    await click(document.querySelector('button[aria-label="메뉴 열기"]'));
    await click(document.querySelector('[role="dialog"] button[aria-label="로그아웃"]'));
    expect(fetch).toHaveBeenCalledWith("/api/auth/logout", expect.objectContaining({ method: "POST", redirect: "error" }));
    expect(localStorage.getItem("concierge:logout")).not.toBeNull();
    expect(client.clear).toHaveBeenCalledTimes(1);
    expect(state.replace).toHaveBeenCalledWith("/login");
    expect(state.refresh).toHaveBeenCalledTimes(1);
  });
});

it.each(["storage", "BroadcastChannel"])("다른 탭 로그아웃(%s)은 일반 관리자 본문과 로그인 기록 캐시를 즉시 비운다", async transport => {
  const listeners = new Set<() => void>();
  vi.stubGlobal("BroadcastChannel", class {
    constructor(name: string) { if (name === "concierge:logout") listeners.add(this.notify); }
    onmessage = () => {};
    close() { listeners.delete(this.notify); }
    notify = () => this.onmessage();
  });
  state.pathname = "/status";
  const key = ["login-events", "status"];
  const history = "최근 로그인 192.0.2.10";
  client.setQueryData(key, history);
  await render(history);
  await act(async () => {
    session.invalidate();
    window.dispatchEvent(new StorageEvent("storage", { key: "unrelated" }));
  });
  expect(host.textContent).toContain(history);
  expect(client.getQueryData(key)).toBe(history);
  expect(state.replace).not.toHaveBeenCalled();
  const remoteLogout = () => {
    if (transport === "storage") window.dispatchEvent(new StorageEvent("storage", { key: "concierge:logout", newValue: "1" }));
    else listeners.forEach(notify => notify());
  };
  await act(async () => { remoteLogout(); remoteLogout(); });
  expect(document.body.textContent).not.toContain(history);
  expect(host.querySelector('[data-slot="admin-shell"]')).toBeNull();
  expect(client.getQueryData(key)).toBeUndefined();
  expect(client.clear).toHaveBeenCalledTimes(1);
  expect(state.replace).toHaveBeenCalledExactlyOnceWith("/login");
  expect(state.refresh).toHaveBeenCalledTimes(1);
  expect(fetch).not.toHaveBeenCalledWith("/api/auth/logout", expect.anything());
  expect(localStorage.getItem("concierge:logout")).toBeNull();
});

it("다른 탭에서 로그아웃을 완료하면 이 탭의 늦은 실패로 재시도 화면을 열지 않는다", async () => {
  await render();
  const pending = Promise.withResolvers<Response>();
  vi.mocked(fetch).mockReturnValueOnce(pending.promise);
  await click(host.querySelector('[aria-label="로그아웃"]'));
  await act(async () => {
    window.dispatchEvent(new StorageEvent("storage", { key: "concierge:logout", newValue: "1" }));
    pending.resolve(new Response(null, { status: 503 }));
  });
  expect(state.replace).toHaveBeenCalledExactlyOnceWith("/login");
  expect(host.querySelector('[role="alert"]')).toBeNull();
  expect(host.querySelector("button")).toBeNull();
  expect(host.textContent).not.toContain("기존 본문");
});

it.each(["503", "network", "invalid-body"])("로그아웃 실패 %s 시 화면을 잠그고 다시 시도한 뒤에만 이동한다", async mode => {
  await render("비공개 본문");
  const pending = Promise.withResolvers<Response>();
  vi.mocked(fetch).mockReturnValueOnce(pending.promise);
  await click(host.querySelector('[aria-label="로그아웃"]'));
  expect(document.body.textContent).not.toContain("비공개 본문");
  expect(client.clear).toHaveBeenCalledTimes(1);
  await act(async () => {
    if (mode === "network") pending.reject(new Error("private"));
    else pending.resolve(Response.json({ error: "private" }, { status: mode === "503" ? 503 : 200 }));
  });
  expect(host.querySelector('[role="alert"]')?.textContent).toContain("로그아웃");
  expect(host.textContent).not.toContain("private");
  expect(state.replace).not.toHaveBeenCalled();
  expect(state.refresh).not.toHaveBeenCalled();
  expect(localStorage.getItem("concierge:logout")).toBeNull();
  await click(host.querySelector("button"));
  expect(state.replace).toHaveBeenCalledExactlyOnceWith("/login");
  expect(state.refresh).toHaveBeenCalledTimes(1);
  expect(localStorage.getItem("concierge:logout")).not.toBeNull();
});

it("운영 화면에서 검증한 권한이 회수·복구되면 본문과 메뉴를 함께 바꾼다", async () => {
  state.pathname = "/ops";
  let names = all;
  vi.mocked(fetch).mockImplementation(async url =>
    url === "/api/auth/session" ? Response.json({ revision: "A" }) : capabilities(names));
  await act(async () => root.render(createElement(AppShell, null,
    createElement(OpsAccess, { required: ["logs"], children: "보호된 로그" }))));
  expect(host.textContent).toContain("보호된 로그");
  expect(links()).toContain("/ops");
  expect(links()).toContain("/ops/resources");
  // 쿼리가 없는 주소도 메뉴의 영역과 이름을 제목으로 쓴다.
  expect(document.querySelector("h1")?.textContent).toBe("모니터링 - 로그·요청 타임라인");
  names = ["calls", "dagster", "failures"];
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  expect(host.textContent).not.toContain("보호된 로그");
  expect(host.textContent).toContain("조회할 권한이 없습니다");
  expect(links()).not.toContain("/ops");
  expect(links()).not.toContain("/ops/resources");
  expect(links()).toContain("/ops?view=calls");
  names = all;
  await click([...host.querySelectorAll("button")].find(button => button.textContent === "다시 시도") ?? null);
  expect(host.textContent).toContain("보호된 로그");
  expect(links()).toContain("/ops");
  expect(links()).toContain("/ops/resources");
});

it("메뉴는 권한 확인 전·회수 후·이전 요청의 지연 응답에도 제한한다", async () => {
  const pending = Promise.withResolvers<Response>();
  vi.mocked(fetch).mockReturnValueOnce(pending.promise);
  await render();
  expect(links().some(href => href?.startsWith("/ops"))).toBe(false);
  await act(async () => pending.resolve(capabilities(all)));
  expect(links()).toContain("/ops/resources");
  vi.mocked(fetch).mockResolvedValueOnce(capabilities(["dagster", "failures", "calls"]));
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  expect(links()).not.toContain("/ops/resources");
  expect(links()).not.toContain("/ops");
  expect(links()).toContain("/ops/overview");
  expect(links()).toContain("/ops?view=schedules");
  expect(links()).toContain("/ops?view=calls");
  const late = Promise.withResolvers<Response>();
  vi.mocked(fetch).mockReturnValueOnce(late.promise);
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  await act(async () => session.invalidate());
  await act(async () => late.resolve(capabilities(all)));
  expect(links().some(href => href?.startsWith("/ops"))).toBe(false);
  expect(links()).toContain("/jobs");
});
