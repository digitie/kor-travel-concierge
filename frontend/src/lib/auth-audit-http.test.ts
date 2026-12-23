import { createServer } from "node:http";
import type { AddressInfo, Socket } from "node:net";
import { afterEach, expect, it, vi } from "vitest";

afterEach(() => { vi.unstubAllEnvs(); vi.resetModules(); });

it("실제 HTTP 정지 요청을 중단하고 응답 스트림과 연결을 회수한 뒤 다음 감사를 저장한다", async () => {
  let mode: "stall" | "stream" | "ok" = "stall";
  let received = 0;
  const sockets = new Set<Socket>();
  const requestSockets: Socket[] = [];
  const server = createServer((request, response) => {
    received += 1;
    requestSockets.push(request.socket);
    request.resume();
    expect(request.url).toBe("/api/v1/admin/auth-events");
    expect(request.headers["x-ktc-actor"]).toBe("ui-auth");
    expect(request.headers["x-ktc-admin-proxy-secret"]).toBe("fake-proxy-secret");
    if (mode === "stall") return;
    response.writeHead(200, { "Content-Type": "application/json" });
    if (mode === "stream") response.write("{");
    else response.end("{}");
  });
  server.on("connection", socket => {
    sockets.add(socket);
    socket.on("close", () => sockets.delete(socket));
  });
  await new Promise<void>(resolve => server.listen(0, "127.0.0.1", resolve));
  const port = (server.address() as AddressInfo).port;
  vi.stubEnv("BACKEND_ORIGIN", `http://127.0.0.1:${port}`);
  vi.stubEnv("KTC_ADMIN_PROXY_SECRET", "fake-proxy-secret");
  const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
  vi.resetModules();
  const { recordAuthEvent } = await import("./auth-audit");
  try {
    const started = performance.now();
    await recordAuthEvent({ eventType: "login", outcome: "denied" });
    expect(performance.now() - started).toBeGreaterThanOrEqual(1900);
    expect(performance.now() - started).toBeLessThan(3500);
    await vi.waitFor(() => expect(requestSockets[0].destroyed).toBe(true));
    mode = "stream";
    await recordAuthEvent({ eventType: "login", outcome: "succeeded" });
    await vi.waitFor(() => expect(requestSockets[1].destroyed).toBe(true));
    mode = "ok";
    await recordAuthEvent({ eventType: "logout", outcome: "succeeded" });
    expect(received).toBe(3);
    // 응답 머리까지 온 기록은 저장된 것이라 본문이 늦어도 실패로 적지 않는다.
    expect(warn.mock.calls).toEqual([["[auth-audit] login/denied: timeout"]]);
  } finally {
    server.closeAllConnections();
    await new Promise<void>((resolve, reject) => server.close(error => error ? reject(error) : resolve()));
  }
}, 10_000);
