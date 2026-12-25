"use client";

import { ErrorText } from "@kor-travel/ui/request-id-note";
import { Toast } from "@kor-travel/toast";
import { XIcon } from "lucide-react";
import { useRef } from "react";

import { ButtonIcon } from "@/components/ButtonIcon";
import { Button } from "@/components/ui/button";

// 공통 Toast(Radix)로 띄운다. 표시 여부는 상위의 되돌리기 상태가 정하므로 자동으로 닫지 않는다.
// 닫힘은 닫기 버튼과 알림 안에서 누른 Escape만 받고 처리 중에는 무시한다.
export function ReviewUndoSnackbar({
  candidateName,
  actionLabel,
  pending,
  disabled,
  error,
  onUndo,
  onDismiss,
}: {
  candidateName: string;
  actionLabel: string;
  pending: boolean;
  disabled: boolean;
  error: string | null;
  onUndo: () => void;
  onDismiss: () => void;
}) {
  const toastRef = useRef<HTMLLIElement>(null);
  // Radix는 문서 전체의 Escape에 닫기를 요청한다. 알림 밖 Escape는 기본 동작을 막지 않고
  // (검색어 지우기·popover 닫기 등이 그대로 동작) 닫기 요청만 무시한다.
  const ignoreCloseRef = useRef(false);
  return (
    <Toast.Root
      ref={toastRef}
      type="background"
      duration={Infinity}
      open
      onOpenChange={(open) => {
        const ignore = ignoreCloseRef.current;
        ignoreCloseRef.current = false;
        if (!open && !ignore && !pending) onDismiss();
      }}
      onEscapeKeyDown={(event) => {
        const inside = event.target instanceof Node && toastRef.current?.contains(event.target) === true;
        ignoreCloseRef.current = !inside;
        // 처리 중 알림 안의 Escape만 막아 초점이 viewport로 옮겨 가지 않게 한다.
        if (inside && pending) event.preventDefault();
      }}
      // 밀어 닫기 표현이 없어 끌기만으로 사라지지 않게 한다. 닫기 버튼과 Escape로 닫는다.
      onSwipeEnd={(event) => event.preventDefault()}
      className="flex flex-col gap-2 rounded-panel border border-border bg-card p-3 shadow-elevated focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <Toast.Title className="text-sm font-medium">
            {candidateName} 후보를 {actionLabel}했습니다.
          </Toast.Title>
          <Toast.Description className="text-xs text-muted-foreground">
            마지막으로 처리한 이 후보만 되돌릴 수 있습니다.
          </Toast.Description>
        </div>
        <Toast.Close asChild>
          <Button
            type="button"
            size="icon-xs"
            variant="ghost"
            aria-label="되돌리기 알림 닫기"
            disabled={pending}
          >
            <XIcon className="size-4" />
          </Button>
        </Toast.Close>
      </div>
      {error ? (
        <p role="alert" className="text-xs text-destructive">
          <ErrorText>{error}</ErrorText>
        </p>
      ) : null}
      <div className="flex justify-end">
        {/* Toast.Action은 누르면 알림을 닫는다. 되돌리기 결과가 나올 때까지 알림을 유지하려고 일반 버튼을 쓴다. */}
        <Button
          type="button"
          size="sm"
          loading={pending}
          disabled={disabled}
          onClick={onUndo}
        >
          <ButtonIcon loading={pending} />
          되돌리기
        </Button>
      </div>
    </Toast.Root>
  );
}
