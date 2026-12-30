// @vitest-environment jsdom

import userEvent from "@testing-library/user-event";
import { Toast } from "@kor-travel/toast";
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ReviewUndoSnackbar } from "./ReviewUndoSnackbar";

let root: Root;
let host: HTMLDivElement;
const onUndo = vi.fn();
const onDismiss = vi.fn();

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  onUndo.mockReset();
  onDismiss.mockReset();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

// AppShell처럼 공통 Toast provider와 viewport 아래에 그린다.
async function render({ pending = false, disabled = false, error = null as string | null } = {}) {
  await act(async () => root.render(createElement(Toast.Provider, { label: "알림" },
    createElement("button", { type: "button", id: "outside" }, "바깥"),
    createElement(ReviewUndoSnackbar, {
      candidateName: "자동 후보 1", actionLabel: "제외", pending, disabled, error, onUndo, onDismiss,
    }),
    createElement(Toast.Viewport, { label: "알림 ({hotkey})" }),
  )));
}

const toast = () => document.querySelector<HTMLLIElement>("li[data-state]");
const button = (name: string) => [...document.querySelectorAll("button")]
  .find((item) => (item.getAttribute("aria-label") ?? item.textContent?.trim()) === name)!;

async function press(target: HTMLElement) {
  target.focus();
  const event = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
  await act(async () => { target.dispatchEvent(event); });
  return event;
}

it("알림 영역에 처리 결과와 되돌리기 동작을 보여주고 자동으로 닫지 않는다", async () => {
  vi.useFakeTimers();
  await render();
  const region = document.querySelector('[role="region"]')!;
  expect(region.getAttribute("aria-label")).toBe("알림 (F8)");
  expect(region.contains(toast())).toBe(true);
  expect(toast()?.textContent).toContain("자동 후보 1 후보를 제외했습니다.");
  expect(toast()?.textContent).toContain("마지막으로 처리한 이 후보만 되돌릴 수 있습니다.");
  await act(async () => { vi.advanceTimersByTime(60_000); });
  expect(toast()?.dataset.state).toBe("open");
  expect(onDismiss).not.toHaveBeenCalled();
});

it("되돌리기는 알림을 닫지 않고 닫기 버튼만 알림을 지운다", async () => {
  await render();
  await act(async () => button("되돌리기").click());
  expect(onUndo).toHaveBeenCalledTimes(1);
  expect(onDismiss).not.toHaveBeenCalled();
  await act(async () => button("되돌리기 알림 닫기").click());
  expect(onDismiss).toHaveBeenCalledTimes(1);
});

it("알림 밖의 Escape는 기본 동작을 막지 않고 되돌리기 기회도 지우지 않는다", async () => {
  await render();
  for (let count = 0; count < 2; count += 1) {
    const event = await press(document.getElementById("outside")!);
    expect(event.defaultPrevented).toBe(false);
  }
  expect(onDismiss).not.toHaveBeenCalled();
  expect(toast()?.dataset.state).toBe("open");
  // 밖에서 무시한 뒤에도 알림 안의 Escape는 그대로 닫는다.
  await press(button("되돌리기"));
  expect(onDismiss).toHaveBeenCalledTimes(1);
});

it("처리 중에는 되돌리기와 닫기를 막고 Escape도 무시한다", async () => {
  await render({ pending: true, error: "복구 결과를 확인하지 못했습니다." });
  // 누른 단추는 초점을 잃지 않게 aria-disabled로 막는다.
  expect(button("되돌리기").getAttribute("aria-disabled")).toBe("true");
  expect(button("되돌리기 알림 닫기").disabled).toBe(true);
  expect(document.querySelector('[role="alert"]')?.textContent).toBe("복구 결과를 확인하지 못했습니다.");
  const inside = toast()!;
  const event = await press(inside);
  expect(onDismiss).not.toHaveBeenCalled();
  // 처리 중에는 알림 안의 Escape를 받아 초점을 알림에 남긴다.
  expect(event.defaultPrevented).toBe(true);
  expect(document.activeElement).toBe(inside);
  const outside = await press(document.getElementById("outside")!);
  expect(outside.defaultPrevented).toBe(false);
  expect(onDismiss).not.toHaveBeenCalled();
});

it("다른 작업이 진행 중이면 되돌리기만 막는다", async () => {
  await render({ disabled: true });
  expect(button("되돌리기").disabled).toBe(true);
  expect(button("되돌리기 알림 닫기").disabled).toBe(false);
});

it("되돌리기 요청 중에는 초점을 유지하고 닫기만 native disabled로 잠근다", async () => {
  const user = userEvent.setup();
  await render();
  const undo = button("되돌리기");
  undo.focus();
  await act(async () => { await user.keyboard("{Enter}"); });
  expect(onUndo).toHaveBeenCalledTimes(1);
  await render({ pending: true });
  expect(document.activeElement).toBe(undo);
  expect(undo.disabled).toBe(false);
  expect(undo.getAttribute("aria-busy")).toBe("true");
  expect(undo.getAttribute("aria-disabled")).toBe("true");
  expect(button("되돌리기 알림 닫기").disabled).toBe(true);
  await act(async () => { await user.keyboard(" {Enter}"); undo.click(); });
  expect(onUndo).toHaveBeenCalledTimes(1);
  await render({ error: "다시 확인하세요." });
  await act(async () => { await user.keyboard("{Enter}"); });
  expect(onUndo).toHaveBeenCalledTimes(2);
});
