#!/usr/bin/env bash
# 운영 concierge UI live e2e 러너(n150). 절차·자격 파일 작성법은 docs/live-ui-testing.md
# "운영 배포 뒤 자동 확인(n150)" 절이 정본이다.
#
# - 자격(아이디·비밀번호·대상 URL)은 root 소유 0600 파일에서만 읽는다. 값은 출력하지 않고,
#   Playwright 컨테이너에는 환경변수 이름만 넘긴다(docker argv에 값이 실리지 않는다).
# - 읽기 전용 live 설정(tests/playwright.live-ui.config.ts)만 돌린다. 쓰기 스펙은
#   KTC_LIVE_E2E_WRITE=1 없이는 수집조차 되지 않는다.
# - n150 test gate(~/gate-slot.sh)를 거쳐 docker를 띄운다.
if [[ $- == *x* ]]; then
  echo "error: bash -x(xtrace)로 실행하지 마세요 — 자격 값이 터미널에 찍힐 수 있습니다" >&2
  exit 2
fi
set -euo pipefail
umask 077

usage() {
  cat <<'USAGE'
사용법:
  scripts/n150-live-ui-e2e.sh [--list] [--grep 패턴] [--grep-invert 패턴] [--max-failures N]

환경변수(모두 선택, 값은 비밀이 아니다):
  KTC_LIVE_E2E_CREDENTIALS  자격 파일 경로(기본 /root/.concierge-e2e.env, root 소유 0600)
  KTC_LIVE_E2E_GATE         test gate 실행 파일(기본 ~/gate-slot.sh)
  KTC_LIVE_E2E_IMAGE        Playwright 이미지(기본 tests/package.json 버전의 공식 noble 이미지)
  KTC_LIVE_E2E_SKIP_NPM_CI  1이면 named volume의 node_modules를 lockfile 검사 없이 재사용한다(디버깅용, 비어 있으면 멈춘다)
  KTC_LIVE_E2E_FORCE_NPM_CI 1이면 캐시한 Node·npm을 다시 만들고 npm ci도 다시 한다(SKIP_NPM_CI와 함께 쓸 수 없다)
  KTC_LIVE_E2E_LOCK_WAIT    다른 러너가 끝나기를 기다릴 최대 초(기본 900)
  KTC_LIVE_E2E_WRITE        1이면 쓰기 스펙(*.write.live.spec.ts)도 수집한다(기본 제외)

의존성: tests/package-lock.json·package.json·.npmrc, Node/npm 버전, npm ci 옵션, 이미지, 아키텍처의 sha256(설치 키)이
node_modules volume의 stamp와 같고 tests/scripts/verify-node-modules-lock.mjs가 트리 = lockfile을 확인하고
Playwright가 tests/scripts/install-probe의 시험 목록을 읽으면 npm ci를 건너뛴다. 아니면 nice/ionice·--prefer-offline으로 npm ci를 한 뒤 같은 검사를 거쳐 stamp를 쓴다.
I/O: ~/gate-slot.sh가 ~/io-guard.sh(PSI io full avg60 ≤ 20%)를 통과한 뒤에만 docker를 띄운다.

자격 파일에 허용하는 키: E2E_ADMIN_USERNAME, E2E_ADMIN_PASSWORD(필수), E2E_BASE_URL(선택,
기본 http://127.0.0.1:12605).
USAGE
}

die() {
  echo "error: $*" >&2
  exit 2
}

pw_args=()
list_only=0
while (($#)); do
  case "$1" in
    -h | --help) usage; exit 0 ;;
    --list) pw_args+=(--list); list_only=1; shift ;;
    --grep | -g | --grep-invert | --max-failures)
      (($# >= 2)) || die "$1에는 값이 필요합니다"
      pw_args+=("$1" "$2"); shift 2 ;;
    --grep=* | --grep-invert=* | --max-failures=*) pw_args+=("$1"); shift ;;
    *) die "허용하지 않는 인자입니다: $1 (설정 파일·reporter·workers는 바꿀 수 없습니다 — --help 참고)" ;;
  esac
done

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
tests_dir="$repo_root/tests"
[[ -f "$tests_dir/playwright.live-ui.config.ts" ]] || die "tests/playwright.live-ui.config.ts가 없습니다: $repo_root"

cred_file="${KTC_LIVE_E2E_CREDENTIALS:-/root/.concierge-e2e.env}"
[[ "$cred_file" == /* ]] || die "KTC_LIVE_E2E_CREDENTIALS는 절대 경로여야 합니다"
gate="${KTC_LIVE_E2E_GATE:-$HOME/gate-slot.sh}"
[[ -x "$gate" ]] || die "test gate 실행 파일이 없습니다: $gate (n150의 ~/gate-slot.sh를 거쳐야 합니다)"
docker_bin="${KTC_LIVE_E2E_DOCKER:-/usr/bin/docker}"
[[ -x "$docker_bin" ]] || die "docker 실행 파일이 없습니다: $docker_bin"

write_opt_in="${KTC_LIVE_E2E_WRITE:-0}"
[[ "$write_opt_in" == 0 || "$write_opt_in" == 1 ]] || die "KTC_LIVE_E2E_WRITE는 0 또는 1이어야 합니다"
skip_npm_ci="${KTC_LIVE_E2E_SKIP_NPM_CI:-0}"
[[ "$skip_npm_ci" == 0 || "$skip_npm_ci" == 1 ]] || die "KTC_LIVE_E2E_SKIP_NPM_CI는 0 또는 1이어야 합니다"
force_npm_ci="${KTC_LIVE_E2E_FORCE_NPM_CI:-0}"
[[ "$force_npm_ci" == 0 || "$force_npm_ci" == 1 ]] || die "KTC_LIVE_E2E_FORCE_NPM_CI는 0 또는 1이어야 합니다"
[[ "$skip_npm_ci" == 0 || "$force_npm_ci" == 0 ]] \
  || die "KTC_LIVE_E2E_SKIP_NPM_CI=1과 KTC_LIVE_E2E_FORCE_NPM_CI=1은 함께 쓸 수 없습니다"
lock_wait="${KTC_LIVE_E2E_LOCK_WAIT:-900}"
[[ "$lock_wait" =~ ^[1-9][0-9]{0,4}$ ]] || die "KTC_LIVE_E2E_LOCK_WAIT는 1~99999초여야 합니다"

# root 권한으로 자격 파일을 검사한 뒤 내용을 stdout으로만 낸다. 파일은 root 소유 일반 파일(심볼릭
# 링크 아님)이고 mode가 0600 또는 0400이어야 하며, 담은 디렉터리도 root 소유에 group·other 쓰기가
# 없어야 한다. 실패 사유에는 uid·mode만 싣고 내용은 싣지 않는다.
root_reader='f=$1
d=$(dirname -- "$f")
if [ -L "$f" ] || [ ! -f "$f" ]; then
  echo "error: 자격 파일이 없거나 일반 파일이 아닙니다: $f" >&2; exit 3
fi
if [ "$(readlink -f -- "$f")" != "$f" ]; then
  echo "error: 자격 파일 경로에 심볼릭 링크나 . / ..가 끼어 있습니다: $f" >&2; exit 3
fi
fm=$(stat -c "%u %a" -- "$f") || exit 3
dm=$(stat -c "%u %a" -- "$d") || exit 3
case "$fm" in
  "0 600" | "0 400") ;;
  *) echo "error: 자격 파일은 root 소유·0600이어야 합니다(현재 uid mode: $fm): $f" >&2; exit 4 ;;
esac
case "$dm" in
  "0 "*) ;;
  *) echo "error: 자격 파일 디렉터리는 root 소유여야 합니다(현재 uid mode: $dm): $d" >&2; exit 4 ;;
esac
if [ $(( 0${dm#* } & 022 )) -ne 0 ]; then
  echo "error: 자격 파일 디렉터리에 group·other 쓰기 권한이 있습니다(mode ${dm#* }): $d" >&2; exit 4
fi
exec cat -- "$f"'

if ((EUID == 0)); then
  reader=(/bin/sh -c "$root_reader" live-e2e-credentials "$cred_file")
else
  sudo -n true 2>/dev/null || die "자격 파일은 root로 읽습니다 — 먼저 'sudo -v'로 sudo 인증을 갱신하세요"
  reader=(sudo -n -- /bin/sh -c "$root_reader" live-e2e-credentials "$cred_file")
fi
credentials="$("${reader[@]}")" || exit $?

declare -A cred=()
lineno=0
while IFS= read -r line || [[ -n "$line" ]]; do
  lineno=$((lineno + 1))
  line="${line%$'\r'}"
  [[ "$line" =~ ^[[:space:]]*(#.*)?$ ]] && continue
  [[ "$line" =~ ^[[:space:]]*export[[:space:]]+(.*)$ ]] && line="${BASH_REMATCH[1]}"
  [[ "$line" =~ ^([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] || die "자격 파일 ${lineno}행이 KEY=VALUE 형식이 아닙니다"
  key="${BASH_REMATCH[1]}"
  value="${BASH_REMATCH[2]}"
  if ((${#value} >= 2)) && [[ ("${value:0:1}" == '"' && "${value: -1}" == '"') || ("${value:0:1}" == "'" && "${value: -1}" == "'") ]]; then
    value="${value:1:${#value}-2}"
  fi
  case "$key" in
    E2E_ADMIN_USERNAME | E2E_ADMIN_PASSWORD | E2E_BASE_URL) ;;
    *) die "자격 파일 ${lineno}행의 키 ${key}는 허용하지 않습니다(E2E_ADMIN_USERNAME·E2E_ADMIN_PASSWORD·E2E_BASE_URL)" ;;
  esac
  [[ -z "${cred[$key]+set}" ]] || die "자격 파일에 ${key}가 두 번 있습니다"
  cred[$key]="$value"
done < <(printf '%s\n' "$credentials")
credentials=""

[[ -n "${cred[E2E_ADMIN_USERNAME]:-}" ]] || die "자격 파일에 E2E_ADMIN_USERNAME이 없습니다"
[[ -n "${cred[E2E_ADMIN_PASSWORD]:-}" ]] || die "자격 파일에 E2E_ADMIN_PASSWORD가 없습니다"
base_url="${cred[E2E_BASE_URL]:-http://127.0.0.1:12605}"
base_url="${base_url%/}"
[[ "$base_url" =~ ^https?://[A-Za-z0-9.-]+(:[0-9]+)?$ ]] || die "E2E_BASE_URL은 scheme://host[:port] 형식이어야 합니다(경로 없이)"
[[ "$base_url" == https://* || "$base_url" =~ ^http://(127\.0\.0\.1|localhost)(:[0-9]+)?$ ]] \
  || die "E2E_BASE_URL은 loopback이 아니면 https여야 합니다(운영 자격이 평문으로 나가지 않게)"

pw_version="$(sed -n 's/.*"@playwright\/test": *"\([0-9][0-9.]*\)".*/\1/p' "$tests_dir/package.json" | head -n 1)"
[[ -n "$pw_version" ]] || die "tests/package.json에서 @playwright/test 정확한 버전을 찾지 못했습니다"
image="${KTC_LIVE_E2E_IMAGE:-mcr.microsoft.com/playwright:v${pw_version}-noble}"
[[ "$image" == mcr.microsoft.com/playwright:* || "$image" == mcr.microsoft.com/playwright@* ]] \
  || die "KTC_LIVE_E2E_IMAGE는 공식 mcr.microsoft.com/playwright 이미지여야 합니다"

# tests/package.json engines·.npmrc engine-strict와 같은 Node/npm. 공식 Playwright 이미지의 Node는
# 패치 버전이 달라 engine-strict npm ci가 실패하므로, 컨테이너 안에서 nodejs.org 공식 tarball을 아래
# SHA-256(SHASUMS256.txt 값)으로 검증해 쓴다.
node_version="26.13.1"
npm_version="12.0.1"
node_sha256_x64="518674de2b621728a5e4486f5fb3b7d2900bb3cc4aa97969edaa463db99f9778"
node_sha256_arm64="80a330b35415382878df18d41afbd106ea89bfb3be0087d6608e289a14c5cc7d"
if [[ -f "$repo_root/.nvmrc" && "$(tr -d '[:space:]' <"$repo_root/.nvmrc")" != "$node_version" ]]; then
  die "러너 Node $node_version이 .nvmrc와 다릅니다 — 고정 tarball과 SHA-256을 함께 갱신하세요"
fi

# 설치 키 — 매 실행 fresh npm ci가 n150 SATA SSD의 PSI io를 끌어올려 IO 게이트(20%)와 부딪혔다
# (2026-12-12). 설치 결과를 정하는 입력 전부의 내용 해시가 같을 때만 node_modules volume을 재사용한다.
install_inputs=""
for input in package-lock.json package.json .npmrc; do
  [[ -f "$tests_dir/$input" ]] || continue
  install_inputs+="$(sha256sum <"$tests_dir/$input" | cut -d' ' -f1)  $input"$'\n'
done
[[ "$install_inputs" == *" package-lock.json"* ]] || die "tests/package-lock.json이 없어 설치 키를 만들 수 없습니다"
npm_ci_args="--no-audit --no-fund --engine-strict --strict-peer-deps --ignore-scripts --prefer-offline"
install_key="$(printf '%snode=%s npm=%s npm_ci=%s image=%s arch=%s\n' "$install_inputs" "$node_version" "$npm_version" \
  "$npm_ci_args" "$image" "$(uname -m)" | sha256sum | cut -d' ' -f1)"

# 컨테이너 안 스크립트. 자격 값은 환경변수로만 들어오고, 출력은 LIVE_E2E_REDACT에 적힌 변수의 값을
# ***로 가린 뒤 터미널에 낸다.
inner=$(cat <<'INNER'
set -euo pipefail
# 같은 저장소 러너가 겹치면 node_modules volume과 tarball을 서로 덮는다 — 차례로 돈다.
exec 9>/tmp/.npm/.live-e2e.lock
if ! flock -n 9; then
  echo "live_e2e_lock=wait 다른 러너가 끝나기를 최대 ${LIVE_E2E_LOCK_WAIT}초 기다립니다"
  flock -w "$LIVE_E2E_LOCK_WAIT" 9 \
    || { echo "error: 다른 러너가 ${LIVE_E2E_LOCK_WAIT}초 안에 끝나지 않았습니다(KTC_LIVE_E2E_LOCK_WAIT로 늘릴 수 있습니다)" >&2; exit 1; }
fi
# 자격 값은 Playwright에만 필요하다. 준비 단계가 띄우는 명령(내려받기·node·npm·설치 검사)에는 보이지 않게
# export를 풀고, Playwright를 띄우기 직전에 되돌린다.
IFS=, read -r -a secret_names <<<"$LIVE_E2E_SECRET_VARS"
export -n "${secret_names[@]}"
case "$(uname -m)" in
  x86_64) node_arch=x64; node_sha="$LIVE_E2E_NODE_SHA256_X64" ;;
  aarch64) node_arch=arm64; node_sha="$LIVE_E2E_NODE_SHA256_ARM64" ;;
  *) echo "error: $(uname -m)용 고정 Node tarball이 없습니다" >&2; exit 1 ;;
esac
node_dist="node-v${LIVE_E2E_NODE_VERSION}-linux-${node_arch}"
node_cache=/tmp/.npm/_live-e2e-node
node_tarball="$node_cache/${node_dist}.tar.gz"
mkdir -p "$node_cache"
if [[ ! -f "$node_tarball" ]] || ! printf '%s  %s\n' "$node_sha" "$node_tarball" | sha256sum -c --status; then
  node_part="$node_cache/.${node_dist}.part"
  node -e 'fetch(process.argv[1]).then(async (r) => { if (!r.ok) throw new Error("HTTP " + r.status); require("fs").writeFileSync(process.argv[2], Buffer.from(await r.arrayBuffer())); }).catch((e) => { console.error(e.message); process.exit(1); })' \
    "https://nodejs.org/dist/v${LIVE_E2E_NODE_VERSION}/${node_dist}.tar.gz" "$node_part"
  printf '%s  %s\n' "$node_sha" "$node_part" | sha256sum -c --status \
    || { echo "error: ${node_dist}.tar.gz SHA-256 불일치" >&2; exit 1; }
  mv -f "$node_part" "$node_tarball"
fi
# 검증된 tarball을 풀고 exact npm을 얹은 Node는 cache volume에 한 번만 만든다(매 실행 압축 해제·
# npm 전역 설치를 하지 않는다). ready 표식은 tarball SHA-256과 npm 버전이다. 표식이 있어도 실행해 본 버전이
# 다르면(volume 손상) 다시 만들고, LIVE_E2E_FORCE_NPM_CI=1이면 늘 다시 만든다.
node_root="$node_cache/${node_dist}-npm${LIVE_E2E_NPM_VERSION}"
node_ready="${node_sha} npm@${LIVE_E2E_NPM_VERSION}"
node_root_ok() {
  [[ -f "$node_root/.live-e2e-node-ready" && "$(cat "$node_root/.live-e2e-node-ready")" == "$node_ready" ]] \
    && [[ "$("$node_root/bin/node" --version 2>/dev/null)" == "v${LIVE_E2E_NODE_VERSION}" ]] \
    && [[ "$(PATH="$node_root/bin:$PATH" "$node_root/bin/npm" --version 2>/dev/null)" == "$LIVE_E2E_NPM_VERSION" ]]
}
if [[ "$LIVE_E2E_FORCE_NPM_CI" == 1 ]] || ! node_root_ok; then
  echo "live_e2e_node=build"
  rm -rf "$node_root" "$node_root.part"
  mkdir -p "$node_root.part"
  tar -xzf "$node_tarball" -C "$node_root.part" --strip-components=1 --no-same-owner
  PATH="$node_root.part/bin:$PATH" "$node_root.part/bin/npm" install --global \
    --no-audit --no-fund "npm@${LIVE_E2E_NPM_VERSION}" >/dev/null
  printf '%s\n' "$node_ready" >"$node_root.part/.live-e2e-node-ready"
  mv "$node_root.part" "$node_root"
  node_root_ok || { echo "error: 새로 만든 Node·npm의 버전이 고정 값과 다릅니다" >&2; exit 1; }
fi
export PATH="$node_root/bin:$PATH"
hash -r
# node_modules 재사용: 설치 키 stamp가 같고 트리가 package-lock.json과 같고 Playwright가 고정된 작은 시험 목록을 읽을 때만
# npm ci를 건너뛴다. 트리 검사는 package.json만 보므로 빠지거나 빈 파일은 실행해 봐야 안다. 저장소의 실제 설정으로
# `--list`를 돌리지는 않는다 — 시험 파일의 오류까지 설치 손상으로 보고 매번 다시 설치한다.
# 설치가 필요하면 nice/ionice(idle)로 낮춘 npm ci가 cache volume을 먼저 본다(--prefer-offline).
install_stamp=/work/node_modules/.live-e2e-install-key
playwright_bin=node_modules/.bin/playwright
node_modules_ok() {
  node scripts/verify-node-modules-lock.mjs /work >/dev/null || return 1
  local out
  out="$("$playwright_bin" test --config scripts/install-probe/playwright.config.ts --list 2>/dev/null)" || return 1
  [[ "$out" == *"Total: 1 test in 1 file"* ]]
}
if [[ "$LIVE_E2E_SKIP_NPM_CI" == 1 ]]; then
  echo "live_e2e_npm=reuse-unchecked"
elif [[ "$LIVE_E2E_FORCE_NPM_CI" != 1 && -f "$install_stamp" && "$(cat "$install_stamp")" == "$LIVE_E2E_INSTALL_KEY" ]] \
  && node_modules_ok; then
  echo "live_e2e_npm=reuse key=${LIVE_E2E_INSTALL_KEY:0:12}"
else
  rm -f "$install_stamp"
  echo "live_e2e_npm=install key=${LIVE_E2E_INSTALL_KEY:0:12}"
  read -r -a npm_ci_args <<<"$LIVE_E2E_NPM_CI_ARGS"
  nice -n 19 ionice -c 3 -t npm ci "${npm_ci_args[@]}" >/dev/null
  node_modules_ok || { echo "error: npm ci 뒤에도 node_modules가 lockfile과 다르거나 Playwright가 실행되지 않습니다" >&2; exit 1; }
  printf '%s\n' "$LIVE_E2E_INSTALL_KEY" >"$install_stamp"
fi
# npx는 쓰지 않는다. 설치된 것이 없으면 고정하지 않은 최신 버전을 내려받아 운영 자격과 함께 실행한다.
[[ -x "$playwright_bin" ]] \
  || { echo "error: 설치된 Playwright가 없습니다($playwright_bin) — KTC_LIVE_E2E_SKIP_NPM_CI 없이 다시 실행하세요" >&2; exit 1; }

redact_js=$(cat <<'JS'
const names = (process.env.LIVE_E2E_REDACT || '').split(',').filter(Boolean);
const secrets = [];
for (const name of names) {
  const value = process.env[name];
  if (value && value.length >= 3) {
    secrets.push(value, encodeURIComponent(value), encodeURIComponent(value).replace(/%20/g, '+'),
      JSON.stringify(value).slice(1, -1), Buffer.from(value).toString('base64'));
    // 접근성 스냅샷(error-context.md)은 공백을 하나로 줄여 적는다.
    const squeezed = value.replace(/\s+/g, ' ').trim();
    if (squeezed.length >= 3 && squeezed !== value) secrets.push(squeezed);
  }
}
secrets.sort((a, b) => b.length - a.length);
const redact = (text) => secrets.reduce((acc, secret) => acc.split(secret).join('***'), text);
if (process.argv[1] === 'scrub') {
  // 실패 산출물(error-context.md·report.json 등 글 파일)에 비밀번호가 남지 않게 덮어쓴다.
  const fs = require('fs');
  const path = require('path');
  let changed = 0;
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const file = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(file);
      else if (entry.isFile() && /\.(md|json|txt|log|html|yml|yaml)$/i.test(entry.name)) {
        const before = fs.readFileSync(file, 'utf8');
        const after = redact(before);
        if (after !== before) { fs.writeFileSync(file, after); changed += 1; }
      }
    }
  };
  if (fs.existsSync(process.argv[2])) walk(process.argv[2]);
  if (changed) console.log(`live_e2e_scrub: 결과 파일 ${changed}개에서 비밀번호 값을 ***로 바꿨습니다`);
} else if (process.argv[1] === 'filter') {
  const rl = require('readline').createInterface({ input: process.stdin });
  rl.on('line', (line) => process.stdout.write(redact(line) + '\n'));
} else {
  const fs = require('fs');
  const [file, startMs] = process.argv.slice(2);
  let report;
  try { report = JSON.parse(fs.readFileSync(file, 'utf8')); } catch {
    console.log('live_e2e_summary: JSON 보고서가 없습니다(Playwright가 시작 전에 멈췄습니다)');
    process.exit(0);
  }
  const stats = report.stats || {};
  if (stats.startTime && Date.parse(stats.startTime) < Number(startMs) - 60_000) {
    console.log('live_e2e_summary: JSON 보고서가 이번 실행의 것이 아닙니다');
    process.exit(0);
  }
  const bad = [];
  const walk = (suite, trail) => {
    for (const child of suite.suites || []) walk(child, [...trail, child.title]);
    for (const spec of suite.specs || []) {
      for (const t of spec.tests || []) {
        if (t.status !== 'unexpected' && t.status !== 'flaky') continue;
        const last = (t.results || []).at(-1);
        const message = ((last && last.error && last.error.message) || '').replace(/\x1b\[[0-9;]*m/g, '').split('\n')[0];
        bad.push(`  - [${t.status}] ${t.projectName ? t.projectName + ' · ' : ''}${spec.file}:${spec.line} ${[...trail, spec.title].filter(Boolean).join(' › ')}${message ? ' — ' + redact(message).slice(0, 300) : ''}`);
      }
    }
  };
  for (const suite of report.suites || []) walk(suite, []);
  for (const error of report.errors || []) {
    const lines = String(error.message || '').replace(/\x1b\[[0-9;]*m/g, '').split('\n');
    bad.unshift(`  - [실행 오류] ${redact(lines.find((line) => line.trim()) || '').slice(0, 300)}`);
  }
  console.log(`live_e2e_summary 통과=${stats.expected ?? 0} 실패=${stats.unexpected ?? 0} flaky=${stats.flaky ?? 0} 건너뜀=${stats.skipped ?? 0} 소요=${Math.round((stats.duration || 0) / 1000)}초`);
  for (const line of bad) console.log(line);
}
JS
)

mkdir -p "$LIVE_E2E_RESULTS_PARENT"
chmod 700 "$LIVE_E2E_RESULTS_PARENT"
# 중단(Ctrl-C·gate 시간 초과)돼도 결과 글 파일의 비밀값을 지우고 소유권을 되돌린다.
export "${secret_names[@]}"
trap 'node -e "$redact_js" scrub "$LIVE_E2E_RESULTS_PARENT" >/dev/null 2>&1 || true; chown -R "$LIVE_E2E_OWNER" "$LIVE_E2E_RESULTS_PARENT" 2>/dev/null || true' EXIT
# 이전 실행의 보고서를 이번 결과로 읽지 않게 비운다.
if [[ -f "$LIVE_E2E_REPORT" ]]; then : >"$LIVE_E2E_REPORT"; fi
start_ms=$(($(date +%s) * 1000))
status=0
"$playwright_bin" test --config "$LIVE_E2E_CONFIG" "$@" 2>&1 | node -e "$redact_js" filter || status=$?
node -e "$redact_js" scrub "$LIVE_E2E_RESULTS_PARENT" || status=1
if [[ "$LIVE_E2E_LIST_ONLY" != 1 ]]; then
  node -e "$redact_js" summary "$LIVE_E2E_REPORT" "$start_ms" || true
fi
exit "$status"
INNER
)

export KTC_LIVE_E2E=1
export E2E_BASE_URL="$base_url"
export E2E_ADMIN_USERNAME="${cred[E2E_ADMIN_USERNAME]}"
export E2E_ADMIN_PASSWORD="${cred[E2E_ADMIN_PASSWORD]}"
cred=()

docker_args=(
  run --rm --init --shm-size=1g --network host
  --env KTC_LIVE_E2E --env E2E_BASE_URL --env E2E_ADMIN_USERNAME --env E2E_ADMIN_PASSWORD
  -e LIVE_E2E_REDACT=E2E_ADMIN_PASSWORD
  -e LIVE_E2E_CONFIG=playwright.live-ui.config.ts
  -e LIVE_E2E_RESULTS_PARENT=/work/test-results
  -e LIVE_E2E_REPORT=/work/test-results/live-ui/report.json
  -e "LIVE_E2E_LIST_ONLY=$list_only"
  -e "LIVE_E2E_OWNER=$(id -u):$(id -g)"
  -e "LIVE_E2E_SKIP_NPM_CI=$skip_npm_ci"
  -e "LIVE_E2E_FORCE_NPM_CI=$force_npm_ci"
  -e "LIVE_E2E_INSTALL_KEY=$install_key"
  -e "LIVE_E2E_NPM_CI_ARGS=$npm_ci_args"
  -e "LIVE_E2E_LOCK_WAIT=$lock_wait"
  -e "LIVE_E2E_NODE_VERSION=$node_version"
  -e "LIVE_E2E_NPM_VERSION=$npm_version"
  -e "LIVE_E2E_NODE_SHA256_X64=$node_sha256_x64"
  -e "LIVE_E2E_NODE_SHA256_ARM64=$node_sha256_arm64"
  -e HOME=/tmp/live-e2e-home
  -e npm_config_cache=/tmp/.npm
  -e PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
  -e PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
  -e PLAYWRIGHT_NO_COPY_PROMPT=1
  -e LIVE_E2E_SECRET_VARS=E2E_ADMIN_PASSWORD,E2E_ADMIN_USERNAME
)
if [[ "$write_opt_in" == 1 ]]; then
  export KTC_LIVE_E2E_WRITE=1
  docker_args+=(--env KTC_LIVE_E2E_WRITE)
fi
# 컨테이너에는 tests/만 싣는다. 배포 트리의 .env 등 나머지 파일은 root 컨테이너에 보이지 않는다.
docker_args+=(
  -v "$tests_dir:/work"
  -v ktc-live-e2e-node-modules:/work/node_modules
  -v ktc-live-e2e-npm-cache:/tmp/.npm
  -w /work
  "$image"
  bash -c "$inner" live-e2e
)
if ((${#pw_args[@]})); then
  docker_args+=("${pw_args[@]}")
fi

echo "live_e2e target=concierge config=tests/playwright.live-ui.config.ts image=$image"
echo "live_e2e credentials=$cred_file (값은 출력하지 않습니다) write_specs=$([[ $write_opt_in == 1 ]] && echo 포함 || echo 제외)"
exec "$gate" "$docker_bin" "${docker_args[@]}"
