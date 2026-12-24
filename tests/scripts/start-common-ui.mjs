import { pbkdf2Sync, randomBytes } from "node:crypto";
import { spawn } from "node:child_process";
import { cpSync, mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

// 사용: node scripts/start-common-ui.mjs [port] [map-key-env]
// - port: 기본 13119(키 없는 지도). 같은 build를 다른 port로 한 번 더 띄울 수 있다.
// - map-key-env: 실행 시 지도 키(KTC_VWORLD_BROWSER_KEY, T-212)로 넘길 값이 든 env 이름. 없으면 키 없음.
//   상위 셸의 KTC_VWORLD_BROWSER_KEY는 쓰지 않는다 — 어느 서버가 키를 갖는지 시험이 정한다.
const [port = "13119", mapKeyEnv] = process.argv.slice(2);
const frontend = fileURLToPath(new URL("../../frontend/", import.meta.url));
const sessionStateDirectory = fileURLToPath(
  new URL(port === "13119" ? "../../.git/common-ui-session/" : `../../.git/common-ui-session-${port}/`, import.meta.url),
);
// git archive에는 .git이 없다. 상태 디렉터리 자체의 private 권한 검사는 앱이 소유한다.
mkdirSync(dirname(sessionStateDirectory), { recursive: true, mode: 0o700 });

const salt = randomBytes(16);
const hash = pbkdf2Sync(process.env.KTC_COMMON_UI_TEST_PASSWORD, salt, 310_000, 32, "sha256");
// 배포 이미지와 같은 파일로 띄운다(frontend/Dockerfile의 runner 단계와 같은 배치).
// 저장소 밖에서 띄운다. 안에서 띄우면 빠진 모듈을 위쪽 node_modules에서 찾아 시험이 통과한다.
const app = mkdtempSync(join(tmpdir(), "concierge-web-"));
// 계정을 여럿 두는 비밀번호 저장소. 띄울 때마다 새로 만든다.
const accounts = mkdtempSync(join(tmpdir(), "concierge-accounts-"));
const { initializePasswordStore } = await import(
  pathToFileURL(join(frontend, "node_modules/@kor-travel/ui/dist/admin-password-rotation.js")).href
);
initializePasswordStore(join(accounts, "password.sqlite"), "test-operator");
process.on("exit", () => { for (const path of [app, accounts]) rmSync(path, { recursive: true, force: true }); });
cpSync(join(frontend, ".next/standalone"), app, { recursive: true, verbatimSymlinks: true });
cpSync(join(frontend, "public"), join(app, "public"), { recursive: true });
cpSync(join(frontend, ".next/static"), join(app, ".next/static"), { recursive: true });
const child = spawn(process.execPath, ["server.js"], {
  cwd: app,
  env: {
    ...process.env,
    HOSTNAME: "127.0.0.1",
    PORT: port,
    BACKEND_ORIGIN: "http://127.0.0.1:1",
    KTC_ADMIN_USERNAME: "test-operator",
    KTC_ADMIN_PASSWORD_HASH: ["pbkdf2_sha256", "310000", salt.toString("base64url"), hash.toString("base64url")].join("$"),
    KTC_UI_SESSION_SECRET: randomBytes(48).toString("hex"),
    KTC_UI_PASSWORD_DB: join(accounts, "password.sqlite"),
    KTC_UI_SESSION_STATE_DIR: sessionStateDirectory,
    KTC_VWORLD_BROWSER_KEY: mapKeyEnv ? (process.env[mapKeyEnv] ?? "") : "",
  },
  stdio: "inherit",
});
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => child.kill(signal));
child.on("exit", code => process.exit(code ?? 1));
