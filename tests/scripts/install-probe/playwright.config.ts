import { defineConfig } from '@playwright/test';

// 운영 러너가 node_modules를 재사용하기 전에 `--list`로만 읽는 고정 설정이다(scripts/n150-live-ui-e2e.sh).
// 저장소의 시험 파일과 섞지 않는다 — 시험 파일의 오류를 설치 손상으로 보고 매번 다시 설치하게 된다.
export default defineConfig({ testDir: '.', reporter: 'list' });
