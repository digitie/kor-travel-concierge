"""작업 큐 상태 변화를 운영 콘솔 원장 이벤트로 — `x.concierge.crawl_run`(T-221 PR 2).

common 설계 §6.2: 도메인 상태 변화는 그 변경을 commit하는 transaction에서 원장에 낸다. `crawl_runs` 상태는 API·
Dagster sensor·run worker·회수 sensor 여러 경로가 바꾸므로 **행 trigger 하나**가 유일한 생산 지점이다(한 사실 한 지점).
이벤트 `data`는 식별자·분류 코드(`crawl_run_id`·`job_type`·`lane`·`state`)뿐이다 — 자유 텍스트·오류 문장 없음(§10).
원장 반영은 common 원장의 두 번 미루는 deferred trigger라 이 trigger가 원장 잠금을 transaction 중간에 쥐지 않는다.

`state`가 바뀌는 UPDATE와 INSERT에만 낸다(heartbeat·진행률 갱신은 내지 않는다). 상태 변경 빈도는 n150 기준 시간당
수 건~수십 건이다(T-220 측정: 유휴 시 run 시간당 2개).

Revision ID: 20261212_0034
Revises: 20261212_0033
"""

from alembic import op

revision = "20261212_0034"
down_revision = "20261212_0033"
branch_labels = None
depends_on = None

FUNCTION = """CREATE OR REPLACE FUNCTION ops_console.crawl_run_event() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $fn$
BEGIN
  IF TG_OP = 'UPDATE' AND NEW.state IS NOT DISTINCT FROM OLD.state THEN
    RETURN NULL;
  END IF;
  PERFORM ops_console.emit_event(
    'x.concierge.crawl_run',
    NEW.id::text,
    'crawl_run.state',
    pg_catalog.jsonb_build_object(
      'crawl_run_id', NEW.id, 'job_type', NEW.job_type, 'lane', NEW.lane, 'state', NEW.state),
    NULL,  -- dedupe_key: 상태 변화마다 한 번만 불리므로 두지 않는다(실행별 키면 첫 이벤트 뒤를 모두 버린다)
    NULL); -- data_ref: 잘라 낸 payload가 없다
  RETURN NULL;
END
$fn$"""
TRIGGER = """CREATE TRIGGER crawl_runs_ops_event AFTER INSERT OR UPDATE OF state ON public.crawl_runs
  FOR EACH ROW EXECUTE FUNCTION ops_console.crawl_run_event()"""


def upgrade():
    # crawl_runs에 trigger를 붙이는 DDL은 짧은 SHARE ROW EXCLUSIVE 잠금을 잡는다 — drain 상태로 적용한다.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(FUNCTION)
    op.execute("REVOKE ALL ON FUNCTION ops_console.crawl_run_event() FROM PUBLIC")
    op.execute(TRIGGER)


def downgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("DROP TRIGGER IF EXISTS crawl_runs_ops_event ON public.crawl_runs")
    op.execute("DROP FUNCTION IF EXISTS ops_console.crawl_run_event()")
