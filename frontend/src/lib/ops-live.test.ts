import { describe, expect, it } from "vitest";

import {
  TicketRateLimiter,
  opaqueSubject,
  normalizeOrigin,
  readAllowedOrigins,
  readOpsLiveUrl,
  readTicketSecret,
} from "./ops-live";

const SECRET = "ops-live-ticket-secret-for-tests-0123456789";

describe("ops live config", () => {
  it("accepts only the API ops live WS URL", () => {
    expect(readOpsLiveUrl({ KTC_OPS_LIVE_URL: "wss://api.example.test/api/v1/admin/ops/live" }, false)).toBe(
      "wss://api.example.test/api/v1/admin/ops/live",
    );
    expect(readOpsLiveUrl({ KTC_OPS_LIVE_URL: "ws://api.example.test/api/v1/admin/ops/live" }, false)).toBeNull();
    expect(readOpsLiveUrl({ KTC_OPS_LIVE_URL: "ws://127.0.0.1:12601/api/v1/admin/ops/live" }, true)).toBe(
      "ws://127.0.0.1:12601/api/v1/admin/ops/live",
    );
    expect(readOpsLiveUrl({ KTC_OPS_LIVE_URL: "wss://api.example.test/other" }, false)).toBeNull();
    expect(readOpsLiveUrl({ KTC_OPS_LIVE_URL: "wss://u:p@api.example.test/api/v1/admin/ops/live" }, false)).toBeNull();
    expect(readOpsLiveUrl({}, false)).toBeNull();
  });

  it("uses the first strong ticket secret and rejects weak, placeholder or shared ones", () => {
    expect(readTicketSecret({ KTC_OPS_LIVE_TICKET_SECRET: `${SECRET}-new,${SECRET}` })).toBe(`${SECRET}-new`);
    expect(readTicketSecret({ KTC_OPS_LIVE_TICKET_SECRET: "short" })).toBeNull();
    expect(readTicketSecret({ KTC_OPS_LIVE_TICKET_SECRET: `<${SECRET}>` })).toBeNull();
    expect(readTicketSecret({ KTC_OPS_LIVE_TICKET_SECRET: SECRET, KTC_ADMIN_PROXY_SECRET: SECRET })).toBeNull();
    expect(readTicketSecret({})).toBeNull();
    // 정본 이름이 우선, 비었으면 옛 이름
    expect(readTicketSecret({ KT_OPS_LIVE_TICKET_SECRET: `${SECRET}-kt`, KTC_OPS_LIVE_TICKET_SECRET: SECRET })).toBe(`${SECRET}-kt`);
    expect(readTicketSecret({ KT_OPS_LIVE_TICKET_SECRET: " ", KTC_OPS_LIVE_TICKET_SECRET: SECRET })).toBe(SECRET);
    expect(readTicketSecret({ KT_OPS_LIVE_TICKET_SECRET: `<${SECRET}>`, KTC_OPS_LIVE_TICKET_SECRET: SECRET })).toBeNull();
    expect(readTicketSecret({ KT_OPS_LIVE_TICKET_SECRET: SECRET, KTC_ADMIN_PROXY_SECRET: SECRET })).toBeNull();
    expect(readTicketSecret({ KT_OPS_LIVE_TICKET_SECRET: "short", KTC_OPS_LIVE_TICKET_SECRET: SECRET })).toBeNull();
  });

  it("normalizes origins like the API", () => {
    expect(normalizeOrigin("HTTPS://Admin.Example.Test:443/", false)).toBe("https://admin.example.test");
    expect(normalizeOrigin("https://admin.example.test:8443", false)).toBe("https://admin.example.test:8443");
    for (const bad of ["null", "*", "https://a.example.test/path", "http://a.example.test", "https://u:p@a.example.test"]) {
      expect(normalizeOrigin(bad, false)).toBeNull();
    }
    expect(normalizeOrigin("http://127.0.0.1:12605", true)).toBe("http://127.0.0.1:12605");
    for (const odd of ["https://관리.example.test", "https:admin.example.test", String.raw`https://a.example.test\x`]) {
      expect(normalizeOrigin(odd, false)).toBeNull();
    }
    expect(
      [...readAllowedOrigins({ KT_OPS_LIVE_ALLOWED_ORIGINS: " https://a.example.test , null " }, false)],
    ).toEqual(["https://a.example.test"]);
  });

  it("limits ticket issues per subject per minute", () => {
    const limiter = new TicketRateLimiter(2);
    expect(limiter.allow("admin", 0)).toBe(true);
    expect(limiter.allow("admin", 1)).toBe(true);
    expect(limiter.allow("admin", 2)).toBe(false);
    expect(limiter.allow("other", 2)).toBe(true);
    expect(limiter.allow("admin", 60_001)).toBe(true);
  });
});

describe("opaque subject", () => {
  it("never carries the admin name", async () => {
    const sub = await opaqueSubject("admin@example.test");
    expect(sub).toMatch(/^[0-9a-f]{24}$/);
    expect(sub).not.toContain("admin");
    expect(await opaqueSubject("admin@example.test")).toBe(sub);
  });
});
