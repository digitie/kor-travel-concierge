import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const testsRoot = path.resolve(scriptDir, "..");
const repoRoot = path.resolve(testsRoot, "..");
const backendDir = path.join(repoRoot, "backend");
const tmpDir = path.join(testsRoot, ".tmp");
const backendPort = process.env.E2E_BACKEND_PORT ?? "18080";
const frontendPort = process.env.E2E_FRONTEND_PORT ?? "13100";
const frontendOrigin = `http://127.0.0.1:${frontendPort}`;
const e2eAdminProxySecret =
  process.env.KTC_E2E_ADMIN_PROXY_SECRET ??
  "kor-travel-concierge-e2e-admin-proxy-secret";
const e2eDatabaseUrl =
  process.env.KTC_E2E_DATABASE_URL ??
  process.env.KTC_TEST_PG_DSN ??
  process.env.DATABASE_URL;

if (!e2eDatabaseUrl) {
  throw new Error(
    "E2E 실행에는 KTC_E2E_DATABASE_URL 또는 KTC_TEST_PG_DSN이 필요합니다.",
  );
}

mkdirSync(tmpDir, { recursive: true });

const python = resolvePython();
const child = spawn(
  python,
  [
    "-m",
    "uvicorn",
    "main:app",
    "--host",
    "127.0.0.1",
    "--port",
    backendPort,
  ],
  {
    cwd: backendDir,
    env: {
      ...process.env,
      // E2E 백엔드는 인증을 우회한다. APP_ENV 기본값(local)도 우회하지만 의도를 명시한다.
      APP_ENV: "e2e",
      DATABASE_URL: e2eDatabaseUrl,
      // `/api/v1/admin/*`는 APP_ENV=e2e에서도 관리자 BFF 공유 비밀을 반드시
      // 검증한다. frontend 런처와 같은 E2E 전용 값을 주입해 하니스를 hermetic하게
      // 유지하고, 호스트의 운영용 KTC_ADMIN_PROXY_SECRET 상속에 의존하지 않는다.
      KTC_ADMIN_PROXY_SECRET: e2eAdminProxySecret,
      // 운영 콘솔 역할이 없으면 권한 조회가 403이고 화면이 세션을 폐기해 설정 화면을 열 수 없다.
      KTC_OPS_USER_ROLES: JSON.stringify({
        admin: ["viewer", "log_reader", "failure_operator", "destructive_admin"],
      }),
      NEXT_PUBLIC_API_BASE_URL: `http://127.0.0.1:${backendPort}`,
      CORS_ALLOW_ORIGINS: [
        frontendOrigin,
        `http://localhost:${frontendPort}`,
      ].join(","),
      RUSTFS_ENDPOINT: "http://127.0.0.1:12101",
      RUSTFS_PUBLIC_BASE_URL: "http://127.0.0.1:12101/kor-travel-concierge",
      RUSTFS_CONSOLE_URL: "http://127.0.0.1:12105",
      RUSTFS_BUCKET_RAW_VIDEOS: "kor-travel-concierge",
      RUSTFS_BUCKET_SUBTITLES: "kor-travel-concierge",
      RUSTFS_BUCKET_FRAMES: "kor-travel-concierge",
      RUSTFS_OBJECT_PREFIX: "features",
      RUSTFS_REGION: "us-east-1",
    },
    stdio: "inherit",
  },
);

forwardSignals(child);

function resolvePython() {
  // E2E 하니스는 Windows 호스트에서도 실행한다(ADR-23 예외). venv interpreter와
  // PATH fallback을 OS별로 해석한다(앱 런타임이 아니라 테스트 런처에 한정된 분기).
  if (process.env.KTC_E2E_PYTHON) {
    return process.env.KTC_E2E_PYTHON;
  }
  const isWindows = process.platform === "win32";
  const local = path.join(
    backendDir,
    ".venv",
    isWindows ? "Scripts/python.exe" : "bin/python",
  );
  if (existsSync(local)) {
    return local;
  }
  return isWindows ? "python.exe" : "python3";
}

function forwardSignals(processToStop) {
  let stopping = false;

  function stop(signal = "SIGTERM") {
    if (stopping) {
      return;
    }
    stopping = true;

    // Windows E2E 호스트에서는 uvicorn 자식 프로세스 트리를 taskkill로 정리해야
    // orphan이 남지 않는다(ADR-23 E2E 예외).
    if (process.platform === "win32" && processToStop.pid) {
      spawnSync("taskkill", ["/pid", String(processToStop.pid), "/t", "/f"], {
        stdio: "ignore",
      });
      process.exit(0);
    }

    processToStop.kill(signal);
    setTimeout(() => {
      if (!processToStop.killed) {
        processToStop.kill("SIGKILL");
      }
      process.exit(0);
    }, 3_000).unref();
  }

  for (const signal of ["SIGINT", "SIGTERM"]) {
    process.on(signal, () => {
      stop(signal);
    });
  }
  processToStop.on("exit", (code, signal) => {
    if (stopping) {
      return;
    }
    if (signal) {
      process.kill(process.pid, signal);
      return;
    }
    process.exit(code ?? 0);
  });
}
