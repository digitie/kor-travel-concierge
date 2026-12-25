// @vitest-environment jsdom

import userEvent from "@testing-library/user-event";
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { Button } from "@/components/ui/button";

import { ConfirmActionButton } from "./ConfirmActionButton";

let root: Root;
let host: HTMLDivElement;
const onConfirm = vi.fn();

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  onConfirm.mockReset();
  vi.unstubAllGlobals();
});

const render = (loading: boolean, confirmDisabled = false) =>
  act(async () =>
    root.render(
      createElement(ConfirmActionButton, {
        title: "이 작업을 삭제할까요?",
        confirmLabel: "삭제",
        confirmDisabled,
        onConfirm,
        trigger: createElement(Button, { type: "button", loading }, "작업 삭제"),
      }),
    ),
  );
const trigger = () => host.querySelector("button")!;
const dialog = () => document.querySelector('[role="alertdialog"]');

it("처리 중인 단추는 클릭과 Enter로 확인 창을 다시 열지 않는다", async () => {
  await render(true);
  await act(async () => { await userEvent.click(trigger()); });
  trigger().focus();
  await act(async () => { await userEvent.keyboard("{Enter}"); });
  expect(document.activeElement).toBe(trigger());
  expect(dialog()).toBeNull();
});

it("취소가 앞에 있고 먼저 초점을 받는다. 실행은 한 번만 한다", async () => {
  await render(false);
  await act(async () => { await userEvent.click(trigger()); });
  const buttons = [...dialog()!.querySelectorAll("button")];
  expect(buttons.map((item) => item.textContent)).toEqual(["취소", "삭제"]);
  expect(document.activeElement).toBe(buttons[0]);
  await act(async () => {
    buttons[1].click();
    buttons[1].click();
  });
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
  expect(onConfirm).toHaveBeenCalledTimes(1);
  expect(dialog()).toBeNull();
});

it("창을 연 뒤 조건이 바뀌면 실행할 수 없고 취소만 된다", async () => {
  await render(false);
  await act(async () => { await userEvent.click(trigger()); });
  await render(false, true);
  const [cancel, confirm] = dialog()!.querySelectorAll("button");
  expect(confirm.disabled).toBe(true);
  await act(async () => { confirm.click(); });
  expect(dialog()).not.toBeNull();
  await act(async () => { cancel.click(); });
  expect(dialog()).toBeNull();
  expect(onConfirm).not.toHaveBeenCalled();
});
