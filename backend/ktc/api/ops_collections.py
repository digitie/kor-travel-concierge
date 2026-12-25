"""운영 콘솔 "수집 일정"(`{ops}/collections`). 읽기는 Common `CollectionConsole`이 하고 여기서는 보기만 연결한다."""

from fastapi import APIRouter
from kortravelcommon.dagster_ops import GraphQL
from kortravelcommon.ops.collection_console import CollectionConsole
from kortravelcommon.ops.read_router import OpsReaders, build_ops_read_router
from kortravelcommon.ops.request_id import current_request_id
from kortravelcommon.ops.resource_reader import ResourceReader
from sqlalchemy.ext.asyncio import AsyncEngine

from ktc.api.ops_access import require_viewer
from ktc.api.ops_resources import HOST
from ktc.core.config import Settings
from ktc.models.collection import COLLECTION_LOADS, SCHEDULE_SETTINGS
from ktc.services.collection_catalog import CATALOG, RECURRING, read_recurring_targets


def build_console(
    engine: AsyncEngine, graphql: GraphQL, resources: ResourceReader, settings: Settings
) -> CollectionConsole:
    # `applier`를 주지 않아 주기를 바꾸는 동작은 등록되지 않는다.
    return CollectionConsole(
        CATALOG,
        location=settings.KTC_DAGSTER_LOCATION,
        graphql=graphql,
        engine=lambda: engine,
        settings_table=SCHEDULE_SETTINGS,
        load_tables=COLLECTION_LOADS,
        resources=resources,
        host=HOST,
        app_labels={settings.KTC_DAGSTER_LOCATION: "Concierge"},
        targets={RECURRING: lambda: read_recurring_targets(engine)},
    )


def build_collections_router(console: CollectionConsole) -> APIRouter:
    return build_ops_read_router(
        OpsReaders(**console.readers()),
        authenticate=require_viewer,
        request_id=lambda _: current_request_id() or "-",
    )
