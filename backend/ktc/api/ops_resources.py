"""관리자 전용 자원 조회. 대상은 서버 설정과 Manager의 배치로 한정한다."""

from time import monotonic

from fastapi import APIRouter, Depends
from kortravelcommon.ops.models import OpsEnvelope, OpsResources
from kortravelcommon.ops.resource_snapshot import read_resources

from ktc.api.ops_reads import envelope, no_cache
from ktc.core.security import require_admin_proxy

_CONTAINERS = (
    ("n150", "kor-travel-concierge-api-latest"),
    ("n150", "kor-travel-concierge-mcp-latest"),
    ("n150", "kor-travel-concierge-ui-latest"),
    ("n150", "kor-travel-concierge-dagster-code-server-latest"),
    ("n150", "kor-travel-dagster-webserver"),
    ("n150", "kor-travel-dagster-daemon"),
)


def build_resources_router(engine, client, settings):
    router = APIRouter(dependencies=[Depends(require_admin_proxy), Depends(no_cache)])

    @router.get("/resources")
    async def resources() -> OpsEnvelope[OpsResources]:
        started = monotonic()
        data, sources = await read_resources(
            engine,
            client,
            prometheus_url=settings.KT_OPS_PROMETHEUS_URL,
            dagster_url=settings.KTC_DAGSTER_URL,
            container_targets=_CONTAINERS,
            shared_network_targets=_CONTAINERS,
            psi_unsupported_hosts=("odroid",),
        )
        return envelope(data, started, sources=sources)

    return router
