# 기존 허가와 외부 구성 요소 고지

전환 이전에 MIT 조건으로 제공한 코드의 고지를 보존한다. 외부 구성 요소에는 각 배포본의 라이선스와 저작권 고지가 적용된다.

## 기존 MIT 고지

```text

MIT License

Copyright (c) 2026 kor-travel-concierge contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

```

## 외부 구성 요소

프로젝트의 [GPL-3.0-or-later](./LICENSE) 표기는 아래 구성 요소의 라이선스를 변경하지 않는다.

| 구성 요소 | 라이선스 | 원본 고지 위치 |
|---|---|---|
| `@kor-travel/ui`, `@kor-travel/tokens`, `@kor-travel/toast` | GPL-3.0-or-later | [프런트엔드 배포본](./frontend/vendor/) 안의 `LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES.md` 및 [테스트용 UI 고지](./tests/vendor/common-ui/NOTICE) |
| shadcn/ui, `@radix-ui/react-focus-scope` | MIT | UI·토큰 배포본의 `SHADCN_LICENSE`(2023 shadcn), Focus Scope 배포본의 `LICENSE`(2022 WorkOS) |
| `vworld-map-core`, `vworld-map-web` | GPL-3.0-only | 각 배포본의 `LICENSE`와 `NOTICE` |
| `lightningcss` | MPL-2.0 | 배포본의 `LICENSE`와 별도 구성 요소 고지 `wasm/NAPI-WASM-NOTICE` |
| MapLibre GL JS 및 지도 워커 | BSD-3-Clause | `maplibre-gl` 배포본의 라이선스 |
| Timescale pg-aiguide | [Apache-2.0 전문](LICENSES/Apache-2.0.txt) | `.agents/skills/`, `.claude/skills/`, `.opencode/skills/`의 원본 출처 및 라이선스 표기 |
