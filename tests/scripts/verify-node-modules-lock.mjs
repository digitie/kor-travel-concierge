#!/usr/bin/env node
// node_modules 트리가 package-lock.json과 같은지 읽기만으로 확인한다.
//
// n150 Playwright 러너(scripts/n150-playwright-runner.sh, kor-travel-concierge는 scripts/n150-live-ui-e2e.sh)는 lockfile 해시가 같으면 named volume의
// node_modules를 재사용하고 `npm ci`를 건너뛴다. 해시 stamp만 믿으면 volume이 중간에 깨지거나
// 누가 손으로 패키지를 넣은 경우를 놓치므로, 재사용 전에 이 검사로 다음을 확인한다.
//   - lockfile의 모든 설치 항목(`node_modules/...` 경로)이 있고 version이 같다
//     (optional·devOptional 항목은 플랫폼 조건으로 빠질 수 있어 없으면 넘어간다).
//   - link 항목(workspace)은 심볼릭 링크다.
//   - 루트와 lockfile이 아는 모든 패키지의 node_modules 안에 lockfile에 없는 패키지가 없다(extraneous).
//     lockfile에 중첩 항목이 하나도 없는 패키지 밑도 본다 — Node는 그 안의 패키지를 먼저 쓴다.
// 파일은 package.json 몇천 개를 읽을 뿐이라 IO가 작다. 실패하면 exit 1이고 러너는 `npm ci`로 되돌린다.
//
// usage: node scripts/verify-node-modules-lock.mjs [repo-root]
import { existsSync, lstatSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

const root = process.argv[2] ?? process.cwd();
const lock = JSON.parse(readFileSync(join(root, "package-lock.json"), "utf8"));
const packages = lock.packages ?? {};
const problems = [];
const known = new Set();
const containers = new Set(["node_modules"]);

for (const [key, meta] of Object.entries(packages)) {
  if (key && !meta.link) containers.add(`${key}/node_modules`); // link는 원본(workspace) 항목이 따로 있다.
  if (!key.includes("node_modules/")) continue; // 루트·workspace 원본은 checkout에 있다.
  known.add(key);
  const dir = join(root, key);
  let stat;
  try {
    stat = lstatSync(dir);
  } catch {
    if (!meta.optional && !meta.devOptional) problems.push(`missing ${key}`);
    continue;
  }
  if (meta.link) {
    if (!stat.isSymbolicLink()) problems.push(`not a link ${key}`);
    continue;
  }
  if (!meta.version) continue;
  let manifest;
  try {
    manifest = JSON.parse(readFileSync(join(dir, "package.json"), "utf8"));
  } catch {
    problems.push(`unreadable ${key}/package.json`);
    continue;
  }
  if (manifest.version !== meta.version) {
    problems.push(`version ${key}: ${manifest.version} != ${meta.version}`);
  }
}

for (const container of containers) {
  const dir = join(root, container);
  if (!existsSync(dir)) continue;
  for (const entry of readdirSync(dir)) {
    if (entry.startsWith(".")) continue; // .bin, .package-lock.json, 러너 stamp
    const names = entry.startsWith("@")
      ? readdirSync(join(dir, entry)).map((name) => `${entry}/${name}`)
      : [entry];
    for (const name of names) {
      const key = `${container}/${name}`;
      if (!known.has(key)) problems.push(`extraneous ${key}`);
    }
  }
}

if (problems.length > 0) {
  console.error(`node_modules가 package-lock.json과 다릅니다(${problems.length}건):`);
  for (const line of problems.slice(0, 20)) console.error(`  - ${line}`);
  process.exit(1);
}
console.log(`node_modules lock 검사 통과: ${known.size}개 항목`);
