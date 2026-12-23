import { pbkdf2Sync, randomBytes, randomUUID } from "node:crypto";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { initializePasswordStore } from "@kor-travel/ui/admin-password-rotation";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { requestSessionStatus } from "@/lib/auth";
import { POST as logout } from "../logout/route";
import { GET as readPassword, POST as changePassword } from "../password/route";
import { POST as login } from "./route";

const origin = "https://admin.test";
const actor = "operator-test";
let directory: string;
let password: string;
let events: Record<string, unknown>[];

function hashed(value: string, iterations = 100_000) {
  const salt = randomBytes(16);
  const digest = pbkdf2Sync(value, salt, iterations, 32, "sha256");
  return ["pbkdf2_sha256", iterations, salt.toString("base64url"), digest.toString("base64url")].join("$");
}

// 시험마다 다른 접속 주소를 써서 실패 횟수가 섞이지 않게 한다. 맨 오른쪽이 프록시가 적은 값이다.
let client = 0;
function request(path: string, body?: object, { cookie = "", ip = `203.0.113.${client}` } = {}) {
  return new NextRequest(`${origin}/api/auth/${path}`, {
    method: body ? "POST" : "GET",
    headers: { cookie, origin, "content-type": "application/json", "x-forwarded-for": `198.51.100.1, ${ip}` },
    body: body && JSON.stringify(body),
  });
}
const signIn = (username = actor, value = password, options = {}) =>
  login(request("login", { username, password: value, next: "/jobs" }, options));
const cookieOf = (response: Response) => response.headers.get("set-cookie")!.split(";")[0]!;

beforeEach(() => {
  client += 1;
  directory = mkdtempSync(join(tmpdir(), "login-"));
  password = randomUUID();
  events = [];
  vi.stubEnv("KTC_ADMIN_USERNAME", actor);
  vi.stubEnv("KTC_ADMIN_SESSION_ROLES", "admin");
  vi.stubEnv("KTC_ADMIN_PASSWORD_HASH", hashed(password));
  vi.stubEnv("KTC_UI_PASSWORD_DB", undefined);
  vi.stubEnv("KTC_UI_SESSION_SECRET", randomUUID() + randomUUID());
  vi.stubEnv("KTC_UI_SESSION_STATE_DIR", directory);
  vi.stubEnv("KTC_UI_PUBLIC_ORIGINS", origin);
  vi.stubEnv("KTC_UI_TRUSTED_PROXY_HOPS", "1");
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => {
    events.push(JSON.parse(String(init.body)) as Record<string, unknown>);
    return Response.json({});
  }));
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  rmSync(directory, { recursive: true, force: true });
});

it("맞는 자격만 로그인시키고 모르는 아이디는 기록에 옮기지 않는다", async () => {
  const signed = await signIn();
  expect(signed.status).toBe(200);
  expect(await signed.json()).toEqual({ ok: true, next: "/jobs" });
  expect(signed.headers.get("set-cookie")).toMatch(/^ktc_ui_session=.*HttpOnly.*SameSite=Strict.*Secure/);
  expect((await signIn(actor, "wrong-password")).status).toBe(401);
  expect((await signIn("typed-secret-by-mistake")).status).toBe(401);
  expect(events).toMatchObject([
    { event_type: "login", outcome: "succeeded", reason: "authenticated", attempted_username: actor, client_ip: `203.0.113.${client}`, next_path: "/jobs" },
    { outcome: "denied", reason: "invalid_credentials", attempted_username: actor },
    { outcome: "denied", reason: "invalid_credentials", attempted_username: "다른 아이디" },
  ]);
  // 기록 API에 없는 칸은 보내지 않는다.
  expect(events[0]).not.toHaveProperty("request_id");
});

it("다른 출처와 Origin 없는 요청, 로그인한 채 다시 로그인하기", async () => {
  const cross = request("login", { username: actor, password });
  cross.headers.set("origin", "https://evil.example");
  expect((await login(cross)).status).toBe(403);
  const missing = request("login", { username: actor, password });
  missing.headers.delete("origin");
  expect((await login(missing)).status).toBe(403);

  const first = cookieOf(await signIn());
  const second = cookieOf(await signIn(actor, password, { cookie: first }));
  // 새 쿠키를 받으면 앞의 쿠키는 복사돼 있어도 통하지 않는다.
  expect(await requestSessionStatus(request("session", undefined, { cookie: first }))).toBe("invalid");
  expect(await requestSessionStatus(request("session", undefined, { cookie: second }))).toBe("valid");
});

it("접속 주소마다 다섯 번 틀리면 잠시 막고 다른 주소는 막지 않는다", async () => {
  for (let i = 0; i < 5; i++) await signIn(i % 2 ? actor : `someone-${i}`, "wrong-password");
  const limited = await signIn();
  expect(limited.status).toBe(429);
  expect(Number(limited.headers.get("retry-after"))).toBeGreaterThan(0);
  expect((await signIn(actor, password, { ip: "192.0.2.77" })).status).toBe(200);
});

it("비밀번호나 세션 비밀의 설정이 없으면 틀린 비밀번호가 아니라 설정 오류로 답한다", async () => {
  vi.stubEnv("KTC_ADMIN_PASSWORD_HASH", undefined);
  expect((await signIn()).status).toBe(503);
  vi.stubEnv("KTC_ADMIN_PASSWORD_HASH", hashed(password));
  vi.stubEnv("KTC_UI_SESSION_SECRET", "a".repeat(40));
  const weak = await signIn();
  expect([weak.status, await weak.json()]).toEqual([503, { error: "AUTH_MISCONFIGURED" }]);
  expect(events.map((event) => event.reason)).toEqual(["misconfigured", "misconfigured"]);
});

it("한 기기에서 비밀번호를 바꾸면 다른 기기의 로그인만 끝난다", async () => {
  const path = join(directory, "password.sqlite");
  initializePasswordStore(path, actor);
  vi.stubEnv("KTC_UI_PASSWORD_DB", path);
  const here = cookieOf(await signIn());
  const there = cookieOf(await signIn());
  const status = (cookie: string) => requestSessionStatus(request("session", undefined, { cookie }));
  expect([await status(here), await status(there)]).toEqual(["valid", "valid"]);

  const next = randomUUID();
  const changed = await changePassword(request("password", {
    current_password: password, new_password: next, expected_version: 0,
  }, { cookie: here }));
  expect(await changed.json()).toEqual({ version: 1 });
  const renewed = cookieOf(changed);
  expect([await status(renewed), await status(here), await status(there)]).toEqual(["valid", "invalid", "invalid"]);
  expect((await readPassword(request("password", undefined, { cookie: renewed }))).status).toBe(200);
  expect((await signIn(actor, password)).status).toBe(401);
  expect((await signIn(actor, next)).status).toBe(200);
});

it("로그아웃하면 쿠키를 지우고 복사된 쿠키도 막는다. 폐기하지 못하면 쿠키를 남긴다", async () => {
  const cookie = cookieOf(await signIn());
  const out = await logout(request("logout", {}, { cookie }));
  expect(out.headers.get("set-cookie")).toContain("Max-Age=0");
  expect(await requestSessionStatus(request("session", undefined, { cookie }))).toBe("invalid");

  const kept = cookieOf(await signIn());
  rmSync(directory, { recursive: true });
  vi.stubEnv("KTC_UI_SESSION_STATE_DIR", "relative-path");
  const failed = await logout(request("logout", {}, { cookie: kept }));
  expect(failed.status).toBe(503);
  expect(failed.headers.get("set-cookie")).toBeNull();
  expect(events.at(-1)).toMatchObject({ event_type: "logout", outcome: "failed", reason: "session_state_unavailable" });
});
