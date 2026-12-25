import { splitRequestId, withRequestId } from "@kor-travel/ui/request-id";

/** 화면이 정한 문구를 보일 때 받은 오류의 요청 번호를 문구 끝에 옮겨 붙인다. 오류가 여럿이면 번호가 있는 첫 오류를 쓰고, 번호가 없으면 문구만 준다. */
export function withErrorRequestId(message: string, ...errors: unknown[]): string {
  const ids = errors.map(error => error instanceof Error ? splitRequestId(error.message).requestId : null);
  return withRequestId(message, ids.find(Boolean) ?? null);
}
