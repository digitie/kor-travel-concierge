"""관리자 전용 자원 조회. 대상은 서버 설정과 Manager의 배치로 한정한다."""

from kortravelcommon.ops.request_id import current_request_id
from kortravelcommon.ops.resource_reader import ResourceReader
from kortravelcommon.ops.resource_router import build_resource_router

from ktc.api.ops_access import ops_principal

_CONTAINERS = (
    ("n150", "kor-travel-concierge-api-latest"),
    ("n150", "kor-travel-concierge-mcp-latest"),
    ("n150", "kor-travel-concierge-ui-latest"),
    ("n150", "kor-travel-concierge-dagster-code-server-latest"),
    ("n150", "kor-travel-dagster-webserver"),
    ("n150", "kor-travel-dagster-daemon"),
)


def build_resources_router(engine, settings):
    return build_resource_router(
        ResourceReader(
            lambda: engine,
            prometheus_url=settings.KT_OPS_PROMETHEUS_URL,
            dagster_url=settings.KTC_DAGSTER_URL,
            container_targets=_CONTAINERS,
            shared_network_targets=_CONTAINERS,
            psi_unsupported_hosts=("odroid",),
        ),
        authenticate=ops_principal,
        request_id=lambda _: current_request_id() or "-",
        reject_query=False,
    )
