# Concierge API Prometheus 경보

[규칙 정본](../deploy/prometheus/alerts.yml)과 [운영 버전 시험](../deploy/prometheus/tests/alerts_test.yml)은 이 저장소에서 관리한다. Manager가 수집 대상과 규칙 사본을 관리한다. Dagster 실행 실패 알림은 기존 경로에 맡긴다.

## 수집과 운영 확인

- 대상은 n150의 `kor-travel-concierge-api`, 포트 `12601`, `GET /metrics`다. 전용 키 설정 시 `X-API-Key`가 필요하다. 설정하지 않은 경우에는 전달 헤더가 없는 허용 CIDR의 직접 연결만 받는다. Manager의 Bearer 헤더만으로 전용 키 인증을 통과할 수 없다. 403이면 실제 접속 주소와 인증 방식을 확인한다. 수집을 위해 허용 대역을 넓히거나 인증을 끄지 않는다.
- API 프로세스별 메모리에 지표가 있으므로 운영 작업자 수가 하나인지 확인한다. 배포 후 Manager에서 `up{job="kor-travel-concierge-api",host="n150"} == 1`과 지표 표본을 먼저 확인한다.
- 확인한 배포 커밋을 사본 머리에 기록하고 Manager에 규칙을 반영한다. 수집 실패가 계속되면 인증·경로·네트워크를 확인한다. 잘못된 경보는 Manager 사본을 이전 판으로 되돌린다.

## 경보 판정

`ScrapeDown`은 수집 실패 5분 후 긴급 경보다. 같은 호스트의 노드 수집기도 중단되면 개별 경보를 억제한다. 수집 대상 자체가 등록되지 않은 경우에는 `up` 표본도 없으므로 등록 여부를 별도로 확인한다.

`Api5xxRatio`는 최근 5분간 오류율 5% 초과, 초당 요청 0.05건 초과, 최근 10분간 오류 5건 이상이 모두 10분 이어지면 긴급 경보다. `Api5xxPresent`는 최근 5분간 오류가 있는 상태가 10분 이어지면 경고한다. 동적 경로의 첫 표본만으로는 증가량을 알 수 없다.

`ktc_http_requests_total`의 `status`를 센다. `/health`, `/readyz`, `/metrics`는 계측과 규칙 양쪽에서 제외한다.

- `RunMetricsStale`은 마지막 갱신 성공 후 5분 초과 상태가 5분 이어지면 경고한다. 첫 성공 전에는 같은 대상에서 수집은 정상이고 갱신 성공 여부와 마지막 성공 시각이 모두 0인 상태가 5분 이어지면 경고한다. 
- `QueueStuck`은 대기 중인 작업이 있고 실행 중인 작업이 없는 상태가 30분 이어지면 경고한다. 실행 중 시계열이 사라져도 0으로 평가한다. 개별 작업의 나이나 수집 간격 사이에 끝난 작업은 알 수 없다. 갱신 시각을 먼저 확인한다.
- `SecretUnreadable`은 저장 키를 5분간 읽지 못하면 긴급 경보를 보내고 복구 후 15분 유지한다. `SECRET_KEY_MISSING`이면 암호화 키 설정, `SECRET_DECRYPT_FAILED`이면 현재 키 목록과 키 교체 이력을, `PROVIDER_KEYS_NOT_LOADED`이면 DB 연결을 확인한다. 키 값·힌트·공급자 이름은 지표에 넣지 않는다.
- 수집 요청에서 DB에 접근하지 않는 기존 계약을 유지한다. API가 뒤에서 20초마다 저장한 키를 읽고 `ktc_secret_unreadable{code}`는 그때의 상태를 낸다. 세 코드가 언제나 0이나 1로 나온다. 다시 읽지 못하면 마지막으로 읽은 상태를 유지하고, 시작한 뒤 한 번도 읽지 못했으면 `PROVIDER_KEYS_NOT_LOADED`가 1이다. 작업 집계는 별도의 30초 갱신이며 실패하면 마지막 정상 집계를 유지한다.

## 검증

CI의 `policy`가 Common 검사기로 `deploy/prometheus/lint.toml`에 따라 이름·라벨·시험 연결을 확인하고 `prom/prometheus:v2.53.1`의 `promtool check rules`와 `promtool test rules`로 판정을 검증한다. API 단위 시험은 인증된 수집 응답에서 규칙의 지표와 라벨을 대조한다. 로컬에 이미지가 없으면 단위 시험의 promtool 단계는 건너뛰지만 워크플로에서는 필수다.
