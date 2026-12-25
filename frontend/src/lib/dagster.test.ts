import { afterEach, describe, expect, it, vi } from "vitest";
import { DagsterAccessError, dagsterData, nativeLink, readDagster } from "./dagster";

const read = () => readDagster("runs", dagsterData.runs, new AbortController().signal);
const meta = { request_id: "local", duration_ms: 0 };
afterEach(() => vi.unstubAllGlobals());

describe("Dagster 공용 조회", () => {
  it("공용 경로의 빈 목록도 정상 결과다", async () => {
    const response = { data: { items: [] }, meta };
    const fetch = vi.fn().mockResolvedValue(Response.json(response));
    vi.stubGlobal("fetch", fetch);
    expect(await read()).toMatchObject(response);
    expect(fetch).toHaveBeenCalledWith("/api/v1/admin/ops/dagster/runs", expect.objectContaining({ cache: "no-store" }));
  });
  it.each([401, 403, 404])("접근할 수 없는 결과를 구별한다 %s", async status => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status, headers: { "X-Request-ID": "req-denied" } })));
    const error = await read().catch((reason: unknown) => reason);
    expect(error).toBeInstanceOf(DagsterAccessError);
    expect((error as Error).message).toContain("(요청 번호 req-denied)");
  });
  it.each([
    Response.json({ detail: "x", request_id: "req-body" }, { status: 503, headers: { "X-Request-ID": "req-header" } }),
    new Response("<html>", { status: 502, headers: { "X-Request-ID": "req-body" } }),
  ])("실패한 요청의 번호를 문구 끝에 붙인다", async response => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response));
    await expect(read()).rejects.toThrow("Dagster 조회 실패 (요청 번호 req-body)");
  });
  it.each([undefined, null, {}, [null], [{ run_id: "1" }]])("손상된 응답을 거절한다 %s", async items => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ data: { items }, meta })));
    await expect(read()).rejects.toThrow();
  });
  it("코드 위치와 실행 로그의 공개 주소만 사용한다", () => {
    const link = (value: string) => nativeLink('<' + value + '>; rel="alternate"');
    expect(link("https://example.invalid/runs/1")).toBe("https://example.invalid/runs/1");
    for (const value of ["javascript:alert(1)", "https://user@example.invalid", "/relative", "https://example.invalid/?x=1"]) {
      expect(link(value)).toBeUndefined();
    }
  });
});
