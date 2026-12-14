import { createErrorRecovery } from "@kor-travel/ui/error-recovery";

export { errorRecoveryMessage, isLikelyRecoverableNextRuntimeError } from "@kor-travel/ui/error-recovery";

export const errorRecovery = createErrorRecovery({
  storagePrefix: "kortravelconcierge.ui.error-reload",
});
export const { errorReloadStorageKey } = errorRecovery;
