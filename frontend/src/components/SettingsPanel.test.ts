// @vitest-environment jsdom

import { Toast } from "@kor-travel/toast";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";

import { SettingsPanel } from "./SettingsPanel";

let retainedSave: () => Promise<void>;
vi.mock("@kor-travel/ui/ai-search", () => ({
  AiSearchSettings({ onSave }: { onSave: (config: { model: string }) => Promise<void> }) {
    retainedSave = () => onSave({ model: "default" });
    return null;
  },
}));

let unmount: () => void;
const settings = {
  gemini_engine_version: "demo", gemini_engine_options: ["demo"],
  gemini_engine_default: "demo", ai_preprompt: "기존 프롬프트",
};

afterEach(async () => {
  await act(async () => unmount());
  vi.unstubAllGlobals();
});

async function render(saveStatus: number, identity: unknown = { actor: "admin", roles: ["viewer", "operator", "admin"] }, view?: "audit" | "credentials") {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("ResizeObserver", class {
    observe = vi.fn();
    unobserve = vi.fn();
    disconnect = vi.fn();
  });
  vi.stubGlobal("matchMedia", () => ({
    matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn(),
  }));
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith("/api/v1/settings") && init?.method === "POST") {
      return saveStatus === 200
        ? Response.json({ status: "ok", settings })
        : Response.json({ detail: "저장 오류" }, { status: saveStatus });
    }
    // 저장 성공 뒤 무효화된 설정을 다시 읽는다.
    if (url.endsWith("/api/v1/settings")) return Response.json(settings);
    if (url.endsWith("/api/v1/settings/provider-keys")) return Response.json({ writable: true, provider_keys: [] });
    if (url.endsWith("/api/v1/admin/public-api-keys")) return Response.json([]);
    if (url === "/api/auth/accounts") return Response.json({
      state: "ready", roles: ["admin", "operator"], events: [],
      accounts: [{ username: "admin", roles: ["admin", "operator"], state: "active", temporary_expires_at: null,
        last_login_at: null, failures_24h: 0, self: true, first: true }],
    });
    if (url.endsWith("/api/v1/admin/me")) return Response.json({ actor: "admin", roles: ["viewer", "operator", "admin"] });
    if (url.includes("/api/v1/audit-logs")) return Response.json([]);
    if (url.includes("/api/v1/admin/login-events")) return Response.json([]);
    return Response.json({
      model: "default", can_edit: true,
      models: [{ id: "default", label: "기존 엔진", available: true }],
    });
  }));
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } });
  client.setQueryData(["runtime-settings"], { ...settings, ai_preprompt: "이전 세션" });
  // 설정 편집은 admin 역할에서만 열린다.
  client.setQueryData(["admin-identity"], identity);
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  unmount = () => {
    root.unmount();
    host.remove();
    client.clear();
  };
  // AppShell처럼 공통 Toast provider와 viewport 아래에 그린다.
  await act(async () => root.render(createElement(QueryClientProvider, { client },
    createElement(Toast.Provider, { label: "알림" },
      createElement<NonNullable<Parameters<typeof SettingsPanel>[0]>>(SettingsPanel, { view }),
      createElement(Toast.Viewport, { label: "알림 ({hotkey})" }),
    ),
  )));
  await vi.waitFor(async () => {
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
    if (view === "audit") expect(host.textContent).toContain("로그인 기록");
    else if (view) expect(host.textContent).toContain("외부에 발급한 키");
    else expect(aiSection()).toBeDefined();
  });
  return client;
}

// AI 엔진 구역(공용 SettingsSection)의 저장 막대.
function aiSection() {
  return [...document.querySelectorAll('[data-slot="settings-section"]')]
    .find(section => [...section.querySelectorAll("[role=heading]")].some(h => h.textContent === "AI 엔진"));
}

async function save() {
  await act(async () => {
    const button = aiSection()?.querySelector<HTMLButtonElement>('[data-slot="settings-save-bar"] button');
    button!.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

it("저장에 성공하면 구역 저장 막대에 완료 안내를 띄운다", async () => {
  await render(200);
  expect(document.body.textContent).toContain("내 비밀번호");
  const groups = [...document.querySelectorAll("[data-section]")];
  expect(groups.map(group => group.getAttribute("data-section"))).toEqual(["general", "providers", "credentials", "audit"]);
  expect(groups[0].contains(aiSection()!)).toBe(true);
  const headings = (section: Element) =>
    [...section.querySelectorAll("h1,h2,h3,h4,h5,h6,[role=heading]")].map(node => node.textContent?.trim());
  expect(headings(groups[1])).toContain("제공기관 API 키");
  expect(headings(groups[2])).toContain("외부에 발급한 키");
  const status = () => aiSection()?.querySelector('[data-slot="settings-notice"][role="status"]');
  expect(status()?.textContent).toBe("");
  await save();
  expect(status()?.textContent).toBe("저장했습니다.");
});

it("저장에 실패하면 완료 안내 대신 오류를 보인다", async () => {
  await render(503);
  await save();
  expect(aiSection()?.querySelector('[data-slot="settings-notice"][role="alert"]')?.textContent)
    .toContain("API 요청 실패(503)");
  expect(document.body.textContent).not.toContain("저장했습니다.");
});

it("identity 응답에 roles가 없으면 관리자로 보지 않고 편집을 잠근다(Common AC-17)", async () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
  await render(200, { actor: "admin" });
  const button = aiSection()?.querySelector<HTMLButtonElement>('[data-slot="settings-save-bar"] button');
  expect(button == null || button.disabled).toBe(true);
  expect(aiSection()?.querySelector("select, [role=combobox]")?.hasAttribute("disabled") ?? true).toBe(true);
  warn.mockRestore();
});

it("감사 화면에서는 로그인과 관리자 감사만 표시한다", async () => {
  await render(200, undefined, "audit");
  expect(document.body.textContent).toContain("최근 감사 로그");
  expect(document.querySelectorAll("[data-section]")).toHaveLength(1);
  expect(document.querySelector('[data-section="audit"]')).not.toBeNull();
  expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).endsWith("/api/v1/settings"))).toBe(false);
  expect(document.body.textContent).toContain("로그인 기록");
  expect(document.querySelector('[data-section="credentials"]')).toBeNull();
});

it("역할 변경과 세션 폐기는 이전 폼과 로그인 기록을 버린다", async () => {
  const client = await render(200);
  const prompt = document.querySelector<HTMLTextAreaElement>("textarea");
  expect(prompt?.value).toBe(settings.ai_preprompt);
  await act(async () => {
    client.setQueryData(["admin-identity"], { actor: "admin", roles: ["viewer"] });
    await new Promise(resolve => setTimeout(resolve, 0));
  });
  expect(prompt?.isConnected).toBe(false);
  expect(document.body.textContent).not.toContain("로그인 기록");
  await act(async () => { window.dispatchEvent(new Event("concierge:logout")); });
  expect(aiSection()).toBeUndefined();
});

it.each(["switch", "failure"])("복원 중 이전 기록과 저장 동작을 폐기한다 (%s)", async outcome => {
  const previous = retainedSave;
  await render(200);
  await vi.waitFor(() => expect(retainedSave).not.toBe(previous));
  const saveBefore = retainedSave;
  let finish!: (response: Response) => void;
  const pending = new Promise<Response>(resolve => { finish = resolve; });
  const fetchMock = vi.mocked(fetch);
  fetchMock.mockClear().mockImplementationOnce(() => pending);
  await act(async () => {
    window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
    await expect(saveBefore()).rejects.toThrow("세션이 만료");
  });
  expect(aiSection()).toBeUndefined();
  expect(document.body.textContent).not.toContain("로그인 기록");
  expect(fetchMock).toHaveBeenCalledOnce();
  await act(async () => {
    finish(outcome === "switch"
      ? Response.json({ actor: "other", roles: ["viewer", "operator", "admin"] })
      : Response.json({}, { status: 503 }));
    await new Promise(resolve => setTimeout(resolve, 10));
  });
  await vi.waitFor(() => {
    if (outcome === "switch") expect(aiSection()).toBeDefined();
    else expect(document.body.textContent).toContain("권한 확인 다시 시도");
  });
  await expect(saveBefore()).rejects.toThrow("세션이 만료");
  expect(fetchMock.mock.calls.some(([, init]) => init?.method && init.method !== "GET")).toBe(false);
});

const providerKeySection = () => [...document.querySelectorAll<HTMLElement>('[data-slot="settings-section"]')]
  .find(section => [...section.querySelectorAll("[role=heading]")].some(h => h.textContent === "제공기관 API 키"));

function providerKeys(writable = true) {
  return {
    writable,
    provider_keys: [{
      key: "kakao_rest_api_key", label: "Kakao REST API", env_var: "KAKAO_REST_API_KEY", env_visible: true,
      source: "db", status: { configured: true, hint: "9f3a", error: null },
      updated_at: "2026-12-20T03:00:00Z", updated_by: "admin",
    }],
  };
}

async function renderProviderKeys(answer: (body: unknown) => Response, writable = true) {
  await render(200);
  const others = vi.mocked(fetch).getMockImplementation()!;
  const sent: unknown[] = [];
  vi.mocked(fetch).mockImplementation(async (url, init) => {
    if (!String(url).endsWith("/api/v1/settings/provider-keys")) return others(url, init);
    if (init?.method !== "PATCH") return Response.json(providerKeys(writable));
    sent.push(JSON.parse(String(init.body)));
    return answer(sent.at(-1));
  });
  // 창에 돌아온 것처럼 다시 확인하게 해 위의 응답으로 새로 그린다.
  await act(async () => { window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true })); });
  await vi.waitFor(async () => {
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
    expect(providerKeySection()?.textContent).toContain("Kakao REST API");
  });
  return sent;
}

it("입력한 외부 API 키만 보내고 거절한 이유를 아는 코드로만 보인다", async () => {
  const sent = await renderProviderKeys(() =>
    Response.json({ code: "INVALID_PROVIDER_KEY", detail: "서버 원문 fake-typed-value" }, { status: 422 }));
  const input = providerKeySection()!.querySelector<HTMLInputElement>("input")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "fake-typed-value");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => {
    providerKeySection()!.querySelector<HTMLButtonElement>('[data-slot="settings-save-bar"] button')!.click();
    await new Promise(resolve => setTimeout(resolve, 0));
  });
  expect(sent).toEqual([{ provider_keys: { kakao_rest_api_key: "fake-typed-value" } }]);
  expect(document.body.textContent).toContain("8~1,024자로 입력해 주세요");
  expect(document.body.textContent).not.toContain("서버 원문");
});

it("암호화 키가 없으면 입력을 막고 지우기만 남긴다", async () => {
  await renderProviderKeys(() => Response.json(providerKeys(false)), false);
  expect(providerKeySection()!.querySelector("input")).toBeNull();
  expect(providerKeySection()!.textContent).toContain("암호화 키가 없어");
  expect([...providerKeySection()!.querySelectorAll("button")].map(b => b.textContent)).toContain("저장한 값 지우기");
});

const headings = () => [...document.querySelectorAll("[role=heading],h1,h2,h3")].map(node => node.textContent?.trim());

it("비밀번호·키 화면은 관리자에게 계정 목록을, 운영자에게 자기 비밀번호만 보인다", async () => {
  await render(200, undefined, "credentials");
  await vi.waitFor(() => expect(headings()).toContain("관리자 계정"));
  expect(aiSection()).toBeUndefined();
  expect(headings().filter(title => title === "내 비밀번호")).toHaveLength(1);
  await act(async () => unmount());
  await render(200, { actor: "second", roles: ["viewer", "operator"] }, "credentials");
  expect(headings()).not.toContain("관리자 계정");
  expect(headings().filter(title => title === "내 비밀번호")).toHaveLength(1);
  expect(vi.mocked(fetch).mock.calls.some(([url]) => url === "/api/auth/accounts")).toBe(false);
});
