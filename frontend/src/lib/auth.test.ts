import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import {
  createConciergeSession,
  requestHasSameOrigin,
  requestSessionStatus,
  sanitizeLocalPath,
  trustedProxyHops,
} from "@/lib/auth";

const STRONG_SECRET = "0123456789abcdef0123456789abcdef01234567"; // >= 32 chars
let directory: string;
let baseEnv: Record<string, string>;
beforeEach(async () => {
  directory = await mkdtemp(join(tmpdir(), "concierge-auth-test-"));
  baseEnv = { KTC_UI_SESSION_SECRET: STRONG_SECRET, KTC_ADMIN_USERNAME: "admin", KTC_UI_SESSION_STATE_DIR: directory };
});
afterEach(async () => { await rm(directory, { recursive: true, force: true }); });

function headers(values: Record<string, string | null>) {
  return { get: (name: string) => values[name.toLowerCase()] ?? null };
}

describe("sanitizeLocalPath", () => {
  it("로컬 경로는 그대로 통과한다", () => {
    expect(sanitizeLocalPath("/destinations")).toBe("/destinations");
  });
  it("미지정/빈 값은 fallback", () => {
    expect(sanitizeLocalPath(null)).toBe("/");
    expect(sanitizeLocalPath("")).toBe("/");
  });
  it("open-redirect 패턴(//, 백슬래시, 비-/ 시작)을 거부한다", () => {
    expect(sanitizeLocalPath("//evil.com")).toBe("/");
    expect(sanitizeLocalPath("/\\evil.com")).toBe("/");
    expect(sanitizeLocalPath("https://evil.com")).toBe("/");
    expect(sanitizeLocalPath("%2F%2Fevil.com")).toBe("/");
  });
});

describe("session cookie sign/verify", () => {
  const at = (ms: number) => () => ms;
  it("정상 발급 토큰은 검증을 통과하고 기존 쿠키 형식(aud·v)을 유지한다", async () => {
    const session = createConciergeSession(baseEnv, at(1_000_000));
    const value = await session.issue("admin");
    expect((await session.verify(value)).status).toBe("valid");
    const payload = JSON.parse(Buffer.from(value.split(".")[0]!, "base64url").toString());
    expect(payload).toMatchObject({ aud: "kor-travel-concierge-ui", v: 2, sub: "admin" });
  });
  it("공용 UI 1.9.0이 발급한 쿠키가 그대로 통한다", async () => {
    await writeFile(join(directory, "nonce"), "0123456789abcdef".repeat(4), { mode: 0o600 });
    const issued = JSON.stringify({
      aud: "kor-travel-concierge-ui", exp: 1800028800, fp: "NU8jjemea-44nNuOxIVRtl6LE3oaCK_vGaXtJlbGxrQ",
      iat: 1800000000, sid: "CdtHCtm5uwNvF8v_SNXmHPIhe3gJReVybWDKxagdUP8", sub: "admin", v: 2,
    });
    const cookie = [Buffer.from(issued).toString("base64url"), "uJNI0IvAKcM-xzW3OzQng51_0gja-UR8DdFKM_6MK9o"].join(".");
    const env = { ...baseEnv, KTC_UI_SESSION_SECRET: "fixture-only-0123456789abcdef0123456789ab" };
    const request = { headers: headers({ "user-agent": "Mozilla/5.0 fixture" }) };
    expect((await createConciergeSession(env, at(1_800_000_060_000)).verify(cookie, request)).status).toBe("valid");
  });
  it("서명 변조 토큰은 거부한다", async () => {
    const session = createConciergeSession(baseEnv, at(1_000_000));
    const [payload] = (await session.issue("admin")).split(".");
    expect((await session.verify(`${payload}.AAAAAAAAAAAAAAAAAAAAAA`)).status).toBe("invalid");
  });
  it("만료된 토큰은 거부한다", async () => {
    const value = await createConciergeSession(baseEnv, at(1_000_000)).issue("admin");
    const future = 1_000_000 + (8 * 60 * 60 + 60) * 1000 + 1000;
    expect((await createConciergeSession(baseEnv, at(future)).verify(value)).status).toBe("invalid");
  });
  it("다른 관리자 계정으로 발급된 토큰은 거부한다", async () => {
    const value = await createConciergeSession(baseEnv, at(1_000_000)).issue("admin");
    const other = createConciergeSession({ ...baseEnv, KTC_ADMIN_USERNAME: "someone-else" }, at(1_000_000));
    expect((await other.verify(value)).status).toBe("invalid");
  });
  it("세션 비밀이 약하면 쿠키가 있어도 misconfigured, 쿠키가 없으면 저장소를 건드리지 않고 invalid", async () => {
    const value = await createConciergeSession(baseEnv).issue("admin");
    const weak = createConciergeSession({ ...baseEnv, KTC_UI_SESSION_SECRET: "short" });
    const request = (cookie?: string) => ({ headers: headers({ cookie: cookie ? `ktc_ui_session=${cookie}` : null }) });
    expect(await requestSessionStatus(request(value), weak)).toBe("misconfigured");
    expect(await requestSessionStatus(request(), weak)).toBe("invalid");
  });
});

describe("requestHasSameOrigin (CSRF origin check)", () => {
  // 프록시가 X-Forwarded-Proto를 안 보내 내부적으로 http로 보이는 요청을 모사.
  function req(origin: string | null, extra: Record<string, string> = {}) {
    return { headers: headers({ origin, ...extra }), url: "http://internal:12605/api/auth/login" };
  }
  const env = { KTC_UI_PUBLIC_ORIGINS: "https://concierge.example.org, https://www.concierge.example.org" };

  it("Origin 헤더가 없으면 거부(docker-manager의 require_frontend_origin과 동일)", () => {
    expect(requestHasSameOrigin(req(null), env)).toBe(false);
  });
  it("재구성된 same-origin이면 통과(화이트리스트 불필요)", () => {
    expect(requestHasSameOrigin(req("http://internal:12605"), env)).toBe(true);
  });
  it("프록시가 proto를 빼먹어도, 신뢰 공개 origin이면 통과", () => {
    expect(requestHasSameOrigin(req("https://concierge.example.org"), env)).toBe(true);
  });
  it("화이트리스트에 없는 외부 origin과 cross-site 요청은 거부(CSRF 방어 유지)", () => {
    expect(requestHasSameOrigin(req("https://evil.example"), env)).toBe(false);
    expect(requestHasSameOrigin(req("http://internal:12605", { "sec-fetch-site": "cross-site" }), env)).toBe(false);
  });
  it("화이트리스트 미설정이면 헤더 기반 검사만(불일치 origin 거부)", () => {
    expect(requestHasSameOrigin(req("https://concierge.example.org"), {})).toBe(false);
  });
});

describe("신뢰하는 프록시의 단 수", () => {
  it("새 이름이 비었을 때만 옛 이름을 읽고 0도 값으로 본다", () => {
    expect(trustedProxyHops({})).toBeUndefined();
    expect(trustedProxyHops({ KTC_UI_TRUST_FORWARDED_IPS: "true" })).toBe("true");
    expect(trustedProxyHops({ KTC_UI_TRUSTED_PROXY_HOPS: " ", KTC_UI_TRUST_FORWARDED_IPS: "1" })).toBe("1");
    expect(trustedProxyHops({ KTC_UI_TRUSTED_PROXY_HOPS: "0", KTC_UI_TRUST_FORWARDED_IPS: "true" })).toBe("0");
  });
});
