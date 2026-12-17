// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
import { describe, expect, it } from "vitest";

import { ADMIN_ROLES_HEADER, sessionRoles, sessionRolesHeader } from "./admin-roles";

const env = (value?: string) => ({ KTC_ADMIN_SESSION_ROLES: value });

describe("관리 세션 역할", () => {
  it("변수가 없으면 기존 단일 관리자처럼 admin이다", () => {
    expect(sessionRoles(env())).toEqual(["viewer", "operator", "admin"]);
    expect(sessionRolesHeader(env())).toBe("viewer,operator,admin");
    expect(ADMIN_ROLES_HEADER).toBe("X-KTC-Roles");
  });

  it.each([
    ["viewer", ["viewer"]],
    ["Operator", ["viewer", "operator"]],
    ["viewer, admin", ["viewer", "operator", "admin"]],
  ])("%s를 계층대로 펼친다", (raw, expected) => {
    expect(sessionRoles(env(raw))).toEqual(expected);
    expect(sessionRolesHeader(env(raw))).toBe(expected.join(","));
  });

  it("빈 값은 역할 없음으로 보내 백엔드가 거부하게 한다", () => {
    expect(sessionRoles(env(""))).toEqual([]);
    expect(sessionRolesHeader(env(" , "))).toBe("");
  });

  it.each(["root", "viewer,root", "destructive_admin"])("모르는 역할 %s는 admin으로 올리지 않는다", (raw) => {
    expect(sessionRoles(env(raw))).toBeNull();
    expect(sessionRolesHeader(env(raw))).toBe("invalid");
  });
});
