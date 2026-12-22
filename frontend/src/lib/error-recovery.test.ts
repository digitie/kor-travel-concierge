import { expect, it, vi } from "vitest";

import { errorRecovery } from "./error-recovery";

it("복구 기록을 읽지 못하면 새로고침을 반복하지 않고 수동 재시도로 해제한다", () => {
  const storage = {
    getItem: () => { throw new Error("저장소 차단"); },
    setItem: vi.fn(),
    removeItem: vi.fn(),
  };
  expect(errorRecovery.claimErrorReloadAttempt("/admin", storage)).toBe(false);
  expect(storage.setItem).not.toHaveBeenCalled();
  errorRecovery.clearErrorReloadAttempt("/admin", storage);
  expect(storage.removeItem).toHaveBeenCalledWith("kortravelconcierge.ui.error-reload:/admin");
});
