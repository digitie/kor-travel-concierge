// @vitest-environment jsdom

import userEvent from "@testing-library/user-event";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";

import { ConfirmForm, type ConfirmFormProps } from "./ConfirmForm";

const noop = () => {};
const props: ConfirmFormProps = {
  candidateId: 1,
  form: { name: "검증 장소", latitude: "", longitude: "", category: "", categoryCode: "" },
  selectedHit: null, categories: [], latitudeInvalid: false, longitudeInvalid: false,
  coordinatesOutOfKorea: false, canSave: false, selectedActionable: true,
  candidateActionPending: false, pendingAction: null, resolutionError: null, announceResolutionError: true, nearbyConflict: null,
  onNameChange: noop, onLatitudeChange: noop, onLongitudeChange: noop, onCategoryChange: noop,
  onSave: noop, onIgnore: noop, onDismissNearbyConflict: noop, onMergeNearbyPlace: noop, onCreateNewNearbyPlace: noop,
};

it.each([[true, 1], [false, 0]])("저장 실패를 알리는 후보 목록이 없을 때만 이 자리에서 알린다 %s", async (announceResolutionError, alerts) => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const host = document.createElement("div");
  const root = createRoot(host);
  try {
    await act(async () => root.render(createElement(ConfirmForm, { ...props, announceResolutionError, resolutionError: "저장하지 못했습니다." })));
    expect(host.textContent).toContain("저장하지 못했습니다.");
    expect(host.querySelectorAll('[role="alert"]')).toHaveLength(alerts);
  } finally {
    await act(async () => root.unmount());
    vi.unstubAllGlobals();
  }
});

it("제외한 뒤 다음 후보로 넘어가면 이어 누른 Enter가 다음 후보를 제외하지 않는다", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const ignored: number[] = [];
  const render = (candidateId: number, pendingAction: ConfirmFormProps["pendingAction"] = null) =>
    act(async () =>
      root.render(
        createElement(ConfirmForm, {
          ...props, candidateId, candidateActionPending: pendingAction != null, pendingAction,
          onIgnore: () => ignored.push(candidateId),
        }),
      ),
    );
  const ignore = () => [...host.querySelectorAll("button")].find((item) => item.textContent === "제외")!;
  const enter = () => act(async () => { await userEvent.keyboard("{Enter}"); });
  try {
    await render(1);
    ignore().focus();
    await enter();
    await render(1, "ignore");
    expect(document.activeElement).toBe(ignore());
    await enter();
    await render(2);
    expect(document.activeElement).toBe(document.body);
    await enter();
    expect(ignored).toEqual([1]);
  } finally {
    await act(async () => root.unmount());
    host.remove();
    vi.unstubAllGlobals();
  }
});
