"use client";

import { useErrorRecovery } from "@kor-travel/ui/error-recovery";
import { redactText } from "@kor-travel/ui/ops";

import { Button } from "@/components/ui/button";
import { errorRecovery } from "@/lib/error-recovery";

import { ArrowLeft, RefreshCw } from "lucide-react";
import { createAppErrorPanel } from "@kor-travel/ui/app-error-panel";
export const AppErrorPanel = createAppErrorPanel({
  Button,
  useRecovery(error, reset) {
    const recovery = useErrorRecovery(error, reset, errorRecovery);
    // 복구 판정은 원본을 쓰고 접힌 상세 영역에도 가린 내용만 렌더링한다.
    return { ...recovery, details: redactText(recovery.details) };
  },
  render({ details, retry, goBack, title, message, inShell }) {
    const Heading = inShell ? "h2" : "h1";
    return (
      <div
        role={inShell ? "alert" : undefined}
        className={
          inShell
            ? "flex min-h-[50vh] w-full items-center justify-center p-2 md:p-6"
            : "flex min-h-screen w-full items-center justify-center bg-surface-page p-6"
        }
      >
        <div className="w-full max-w-md rounded-panel border border-border bg-card p-6">
          <p className="ktc-eyebrow">UI Runtime Error</p>
          <Heading className="mt-2 text-[22px] font-extrabold tracking-[-0.03em] text-text-strong">
            {title}
          </Heading>
          <p className="mt-2 text-sm text-text-secondary">{message}</p>
          <div className="mt-4 flex flex-wrap gap-2">
            <Button onClick={retry}>
              <RefreshCw />
              다시 시도
            </Button>
            <Button variant="outline" onClick={goBack}>
              <ArrowLeft />
              이전 화면
            </Button>
          </div>
          <details className="mt-4">
            <summary className="cursor-pointer text-xs text-text-secondary">오류 정보</summary>
            <pre className="mt-2 overflow-auto text-xs text-text-tertiary">
              {details || "no details"}
            </pre>
          </details>
        </div>
      </div>
    );
  },
});
export default AppErrorPanel;
