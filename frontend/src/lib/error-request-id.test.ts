import { expect, it } from "vitest";
import { withErrorRequestId } from "./error-request-id";
import { responseError } from "./ops-read";

it("받은 오류의 요청 번호만 화면 문구에 옮긴다", () => {
  const received = responseError(new Response(null, { status: 503, headers: { "X-Request-ID": "req-1" } }));
  expect(received.status).toBe(503);
  expect(withErrorRequestId("읽지 못했습니다.", received)).toBe("읽지 못했습니다. (요청 번호 req-1)");
  expect(withErrorRequestId("읽지 못했습니다.", new TypeError("Failed to fetch"))).toBe("읽지 못했습니다.");
  expect(withErrorRequestId("읽지 못했습니다.", null)).toBe("읽지 못했습니다.");
  expect(withErrorRequestId("읽지 못했습니다.", new TypeError("Failed to fetch"), received)).toBe("읽지 못했습니다. (요청 번호 req-1)");
});
