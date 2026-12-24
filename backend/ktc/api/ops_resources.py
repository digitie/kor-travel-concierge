"""관리자 전용 자원 조회. 대상은 서버 설정과 Manager의 배치로 한정한다."""

from kortravelcommon.ops.request_id import current_request_id
from kortravelcommon.ops.resource_reader import ResourceReader
from kortravelcommon.ops.resource_router import build_resource_router

from ktc.api.ops_access import ops_principal

#: 이 앱의 컨테이너가 도는 서버.
HOST = "n150"
_CONTAINERS = (
    (HOST, "kor-travel-concierge-api-latest"),
    (HOST, "kor-travel-concierge-mcp-latest"),
    (HOST, "kor-travel-concierge-ui-latest"),
    (HOST, "kor-travel-concierge-dagster-code-server-latest"),
    (HOST, "kor-travel-dagster-webserver"),
    (HOST, "kor-travel-dagster-daemon"),
)


def build_resource_reader(engine, settings) -> ResourceReader:
    return ResourceReader(
        lambda: engine,
        prometheus_url=settings.KT_OPS_PROMETHEUS_URL,
        dagster_url=settings.KTC_DAGSTER_URL,
        container_targets=_CONTAINERS,
        shared_network_targets=_CONTAINERS,
        psi_unsupported_hosts=("odroid",),
    )


def build_resources_router(reader: ResourceReader):
    return build_resource_router(
        reader,
        authenticate=ops_principal,
        request_id=lambda _: current_request_id() or "-",
        reject_query=False,
    )
