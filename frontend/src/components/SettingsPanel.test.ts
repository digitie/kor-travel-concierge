// @vitest-environment jsdom

import { Toast } from "@kor-travel/toast";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";

import { SettingsPanel } from "./SettingsPanel";

let unmount: () => void;
const settings = {
  gemini_engine_version: "demo", gemini_engine_options: ["demo"],
  gemini_engine_default: "demo", ai_preprompt: "기존 프롬프트",
};

afterEach(async () => {
  await act(async () => unmount());
  vi.unstubAllGlobals();
});

async function render(saveStatus: number) {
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
    if (url.endsWith("/api/v1/admin/public-api-keys")) return Response.json([]);
    return Response.json({
      model: "default", can_edit: false,
      models: [{ id: "default", label: "기존 엔진", available: true }],
    });
  }));
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } });
  client.setQueryData(["categories"], []);
  client.setQueryData(["public-api-keys"], []);
  client.setQueryData(["runtime-settings"], settings);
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
      createElement(SettingsPanel),
      createElement(Toast.Viewport, { label: "알림 ({hotkey})" }),
    ),
  )));
}

async function save() {
  await act(async () => {
    document.getElementById("settings-save-button")!.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

it("저장에 성공하면 공통 알림 영역에 완료 알림을 띄운다", async () => {
  await render(200);
  expect(document.getElementById("success-toast")).toBeNull();
  await save();
  const toast = document.getElementById("success-toast");
  expect(toast?.textContent).toBe("저장했습니다.");
  expect(document.querySelector('[role="region"]')?.contains(toast)).toBe(true);
});

it("저장에 실패하면 완료 알림을 만들지 않는다", async () => {
  await render(503);
  await save();
  expect(document.getElementById("success-toast")).toBeNull();
  expect(document.body.textContent).toContain("API 요청 실패(503)");
});
