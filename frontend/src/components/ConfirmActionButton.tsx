"use client";

import { useRef, type ReactElement, type ReactNode } from "react";

import { TriggerConfirm } from "@kor-travel/ui/confirm-dialog";
import { AlertDialogCancel, AlertDialogContent } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";

// window.confirm 대체 — 파괴적 액션 공통 확인 다이얼로그.
// trigger로 받은 버튼을 그대로 렌더하고, 확인을 누르면 onConfirm을 실행한다.
export function ConfirmActionButton({
  trigger,
  title,
  description,
  confirmLabel,
  confirmDisabled = false,
  confirmVariant = "destructive",
  onConfirm,
}: {
  /** 트리거로 쓸 버튼 요소(스타일·아이콘은 호출부가 정한다) */
  trigger: ReactElement;
  title: string;
  description?: ReactNode;
  /** 무엇을 하는지 적은 동사. */
  confirmLabel: string;
  /** 창을 연 뒤 조건이 바뀌어 더는 실행할 수 없을 때. */
  confirmDisabled?: boolean;
  confirmVariant?: "default" | "destructive" | "outline";
  onConfirm: () => void;
}) {
  // 창이 닫히는 움직임 동안에도 단추는 남아 있다. 연 뒤 한 번만 실행한다.
  const confirmed = useRef(false);
  return (
    <TriggerConfirm
      Content={AlertDialogContent}
      trigger={trigger}
      onOpenChange={(open) => {
        if (open) confirmed.current = false;
      }}
      title={title}
      description={description}
      footer={(close) => (
        <>
          <AlertDialogCancel asChild>
            <Button type="button" variant="outline" size="sm">
              취소
            </Button>
          </AlertDialogCancel>
          <Button
            type="button"
            size="sm"
            variant={confirmVariant}
            disabled={confirmDisabled}
            onClick={() => {
              if (confirmed.current) return;
              confirmed.current = true;
              close();
              onConfirm();
            }}
          >
            {confirmLabel}
          </Button>
        </>
      )}
    />
  );
}
