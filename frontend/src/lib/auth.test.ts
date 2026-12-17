import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import {
  clientIpForSecurity,
  createConciergeSession,
  loginBucket,
  requestHasSameOrigin,
  requestSessionStatus,
  sanitizeLocalPath,
  verifyAdminLogin,
} from "@/lib/auth";

const STRONG_SECRET = "0123456789abcdef0123456789abcdef01234567"; // >= 32 chars
let directory: string;
let baseEnv: Record<string, string>;
beforeEach(async () => {
  directory = await mkdtemp(join(tmpdir(), "concierge-auth-test-"));
  baseEnv = { KTC_UI_SESSION_SECRET: STRONG_SECRET, KTC_ADMIN_USERNAME: "admin", KTC_UI_SESSION_STATE_DIR: directory };
});
afterEach(async () => { await rm(directory, { recursive: true, force: true }); });

// 기존 발급기(`pbkdf2_sha256$반복$salt$hash`, 패딩 없는 base64url)와 같은 형식의 시험용 해시.
async function hashPassword(password: string, iterations = 310_000): Promise<string> {
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(password), "PBKDF2", false, ["deriveBits"]);
  const bits = new Uint8Array(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations }, key, 256));
  const b64 = (bytes: Uint8Array) => Buffer.from(bytes).toString("base64url");
  return ["pbkdf2_sha256", String(iterations), b64(salt), b64(bits)].join("$");
}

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

describe("verifyAdminLogin", () => {
  it("올바른 자격은 ok, 틀린 비밀번호·다른 계정은 invalid", async () => {
    const env = { ...baseEnv, KTC_ADMIN_PASSWORD_HASH: await hashPassword("correct-horse") };
    expect(await verifyAdminLogin({ username: "admin", password: "correct-horse" }, env)).toBe("ok");
    expect(await verifyAdminLogin({ username: "admin", password: "wrong" }, env)).toBe("invalid");
    expect(await verifyAdminLogin({ username: "intruder", password: "correct-horse" }, env)).toBe("invalid");
  });
  it("기존 발급기의 최소 반복 횟수와 200만 회 초과 설정을 모두 지원한다", async () => {
    const input = { username: "admin", password: "테스트 공백 유지 " };
    for (const iterations of [100_000, 2_000_001]) {
      const env = { ...baseEnv, KTC_ADMIN_PASSWORD_HASH: await hashPassword(input.password, iterations) };
      expect(await verifyAdminLogin(input, env)).toBe("ok");
    }
  });
  it("반복 횟수가 부족하거나 세션 서명 설정이 약하면 로그인을 허용하지 않는다", async () => {
    const input = { username: "admin", password: "테스트" };
    const env = { ...baseEnv, KTC_ADMIN_PASSWORD_HASH: await hashPassword(input.password, 99_999) };
    expect(await verifyAdminLogin(input, env)).toBe("invalid");
    expect(await verifyAdminLogin(input, { ...env, KTC_UI_SESSION_SECRET: "short" })).toBe("misconfigured");
    // 길이만 넘는 예시 값도 약한 비밀로 본다(공용 isStrongSessionSecret).
    expect(await verifyAdminLogin(input, { ...env, KTC_UI_SESSION_SECRET: "a".repeat(40) })).toBe("misconfigured");
  });
  it("잘못 인코딩된 해시는 오류를 노출하지 않고 거부한다", async () => {
    const input = { username: "admin", password: "테스트" };
    const parts = (await hashPassword(input.password)).split("$");
    parts[2] = "!";
    expect(await verifyAdminLogin(input, { ...baseEnv, KTC_ADMIN_PASSWORD_HASH: parts.join("$") })).toBe("invalid");
  });
  it("해시/세션시크릿 미설정 시 misconfigured", async () => {
    expect(await verifyAdminLogin({ username: "admin", password: "x" }, baseEnv)).toBe("misconfigured");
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

describe("신뢰 프록시 IP와 로그인 버킷", () => {
  const forwarded = { headers: headers({ "x-forwarded-for": "198.51.100.7, 203.0.113.9" }) };
  it("신뢰 설정이 없으면 전달 헤더를 믿지 않는다", () => {
    expect(clientIpForSecurity(forwarded, {})).toBeNull();
  });
  it("기존 참 플래그는 1단으로 보고 XFF 오른쪽 값을 쓴다(왼쪽 위조 값은 무시)", () => {
    expect(clientIpForSecurity(forwarded, { KTC_UI_TRUST_FORWARDED_IPS: "true" })).toBe("203.0.113.9");
    expect(clientIpForSecurity(forwarded, { KTC_UI_TRUST_FORWARDED_IPS: "2" })).toBe("198.51.100.7");
  });
  it("버킷은 IP·계정 해시이며 계정 대소문자를 구분하지 않는다", async () => {
    const env = { KTC_UI_TRUST_FORWARDED_IPS: "1" };
    const bucket = await loginBucket(forwarded, "Admin", env);
    expect(bucket).toMatch(/^[0-9a-f]{64}$/);
    expect(await loginBucket(forwarded, "admin ", env)).toBe(bucket);
    expect(await loginBucket(forwarded, "victim", env)).not.toBe(bucket);
    expect(await loginBucket(forwarded, "Admin", {})).not.toBe(bucket);
  });
});
