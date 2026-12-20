"use client";

import { useMapBasemap } from "@kor-travel/ui/map-engine";
import {
  MapEngineState,
  MapStatusOverlay,
  MapWebGLGuard,
  createMapCameraStore,
  createMapEngineLoader,
  useMapEngineModule,
  useMapRetry,
  useVWorldKey,
  createMapStatusFallback,
} from "@kor-travel/ui/map-engine";
import { keylessMapStyle } from "@kor-travel/ui/vworld-key";
import { useStore } from "zustand";
import { useCallback, useLayoutEffect, useMemo, useState } from "react";
import type { MapLibreMap } from "vworld-map-web";

import type { DestinationSummary } from "@/lib/api";

// 엔진 적재·worker 경로·WebGL 사전 확인·로딩/실패 표시·카메라 저장소는 `@kor-travel/ui/map-engine`이 맡는다
// (common `docs/architecture/vworld-map-engine.md`). 이 파일에는 장소 마커·팝업만 남는다.
// 로딩·실패 판은 `MapStatusOverlay`(vworld-map-web 1.1.0 `errorFallback`)다. 실패 판은 코드만 보이고 원본 오류·URL·키는
// 그리지 않는다. WebGL 검사 context 해제 확인(unreleasable)은 엔진이 하지 않아 `MapWebGLGuard`를 남긴다.
// maplibre-gl 6의 worker는 predev/prebuild가 `public/maplibre/`로 복사한 파일을 가리킨다
// (`DEFAULT_MAPLIBRE_WORKER_URL`, @kor-travel/ui/copy-maplibre-worker.mjs).
// `next/dynamic`은 거부된 chunk 적재를 캐시하므로 `useMapEngineModule`로 받아 "지도 다시 시도"가 chunk 실패도 회복한다.
const engineLoader = createMapEngineLoader({
  loadEngine: () => import("vworld-map-web"),
  loadMapLibre: () => import("maplibre-gl"),
});

type VWorldMapProps = {
  places: DestinationSummary[];
  selectedPlaceId: number | null;
  onSelectPlace: (placeId: number) => void;
  focusKey?: number;
};

type VisiblePlace = {
  place: DestinationSummary;
  // 1-based 목록 행 번호(places 배열 index + 1)와 동기화한 마커 번호.
  number: number;
  lngLat: [number, number];
};

const KOREA_CENTER: [number, number] = [127.8, 36.4];
const KOREA_MAX_BOUNDS: [[number, number], [number, number]] = [
  [123.0, 31.0],
  [133.5, 40.8],
];
const INITIAL_ZOOM = 6.2;
const VWORLD_MIN_ZOOM = 6;
const FOCUS_ZOOM = 12;
// 원격 source가 없는 배경이라 더미 키나 외부 VWorld 타일 요청을 만들지 않는다. 모듈 범위에서 한 번 만든다.
const KEYLESS_MAP_STYLE = keylessMapStyle();
// 스타일 적재 상한. 그 뒤 타일이 멈추면 로딩 판의 지연 안내(기본 20초)가 다시 시도를 준다.
const MAP_LOAD_TIMEOUT_MS = 15_000;
const RETRY_LABEL = "지도 다시 시도";
const RETRY_COPY = { retryLabel: RETRY_LABEL };
const mapErrorFallback = createMapStatusFallback({
  copy: { "map-init-error": RETRY_COPY, "style-load-failed": RETRY_COPY, "load-timeout": RETRY_COPY, default: RETRY_COPY },
});

export function VWorldMap({
  places,
  selectedPlaceId,
  onSelectPlace,
  focusKey = 0,
}: VWorldMapProps) {
  // 실행 시 서버 env에서 받은 키(T-212). 비면 키 없는 style로 마커만 그린다.
  const { apiKey: vworldKey, configured } = useVWorldKey();
  const basemap = useMapBasemap();
  const { attempt: mapAttempt, retry: retryMap } = useMapRetry();
  const engine = useMapEngineModule(engineLoader, mapAttempt);
  const [camera] = useState(() => createMapCameraStore(INITIAL_ZOOM, FOCUS_ZOOM));
  // zoom만 바뀌면 이 구독 값은 그대로라 마커와 팝업을 다시 그리지 않는다.
  const cameraTarget = useStore(camera.store, (state) => state.target);

  const visiblePlaces = useMemo<VisiblePlace[]>(
    () =>
      places
        .map((place, index) => ({
          place,
          number: index + 1,
          lngLat: getLngLat(place),
        }))
        .filter((entry): entry is VisiblePlace => entry.lngLat != null),
    [places],
  );

  const selectedPlaceCoordinates = useMemo(() => {
    if (selectedPlaceId == null) {
      return null;
    }
    const entry = visiblePlaces.find(({ place }) => place.place_id === selectedPlaceId);
    return entry ? { place: entry.place, lngLat: entry.lngLat } : null;
  }, [visiblePlaces, selectedPlaceId]);

  useLayoutEffect(() => {
    if (selectedPlaceId != null && selectedPlaceCoordinates) {
      camera.focus(selectedPlaceId, selectedPlaceCoordinates.lngLat, focusKey);
    }
    // 선택 해제 시 이전 카메라 목표를 유지한다.
  }, [camera, focusKey, selectedPlaceCoordinates, selectedPlaceId]);

  const handleCameraTrackingEvent = useCallback((event: { target: MapLibreMap }) => {
    camera.trackZoom(event.target.getZoom());
  }, [camera]);

  return (
    <div
      id="vworld-map-container"
      role="region"
      aria-label="VWorld 지도"
      data-status={configured ? "vworld" : "fallback"}
      // 다시 시도 뒤 지도가 뜨면 초점이 이 영역으로 돌아온다(MapStatusOverlay 초점 넘겨주기).
      tabIndex={-1}
      className="relative h-full w-full"
    >
      <MapWebGLGuard key={mapAttempt} onRetry={retryMap}>
        {engine.status === "failed" ? (
          // 엔진 chunk 적재 실패: 재마운트로 다시 적재한다.
          <MapStatusOverlay state="error" code="map-init-error" retry={retryMap} retryable copy={RETRY_COPY} />
        ) : engine.status === "loading" ? (
          <MapStatusOverlay state="loading" onRetry={retryMap} retryLabel={RETRY_LABEL} />
        ) : (
          <engine.engine.VWorldMapView
            apiKey={vworldKey}
            mapStyle={configured ? undefined : KEYLESS_MAP_STYLE}
            {...basemap.mapProps}
            center={KOREA_CENTER}
            zoom={INITIAL_ZOOM}
            minZoom={VWORLD_MIN_ZOOM}
            maxBounds={KOREA_MAX_BOUNDS}
            navigation
            geolocate={false}
            scale={false}
            cameraTarget={cameraTarget}
            onZoomEnd={handleCameraTrackingEvent}
            onMoveEnd={handleCameraTrackingEvent}
            loadTimeoutMs={MAP_LOAD_TIMEOUT_MS}
            errorFallback={mapErrorFallback}
            loadingSkeleton={<MapStatusOverlay state="loading" onRetry={retryMap} retryLabel={RETRY_LABEL} />}
            unsupportedTileFallback={{ label: "VWorld 타일" }}
            className="h-full w-full"
          >
            {visiblePlaces.map(({ place, number, lngLat }) => (
              <engine.engine.Marker
                key={place.place_id}
                lngLat={lngLat}
                anchor="bottom"
                selected={place.place_id === selectedPlaceId}
                ariaLabel={`${number}번 ${place.name} 선택`}
                interactionId={String(number)}
                onClick={() => onSelectPlace(place.place_id)}
              >
                <MarkerBadge number={number} selected={place.place_id === selectedPlaceId} />
              </engine.engine.Marker>
            ))}
            {selectedPlaceCoordinates ? (
              <engine.engine.Popup
                lngLat={selectedPlaceCoordinates.lngLat}
                offset={18}
                closeButton={false}
                closeOnClick={false}
              >
                <strong>{selectedPlaceCoordinates.place.name}</strong>
              </engine.engine.Popup>
            ) : null}
          </engine.engine.VWorldMapView>
        )}
      </MapWebGLGuard>
      {configured && engine.status === "ready" ? basemap.controls : null}
      {!configured ? <MapEngineState kind="keyless" overlay /> : null}
    </div>
  );
}

function MarkerBadge({ number, selected }: { number: number; selected: boolean }) {
  return (
    <span
      style={{
        width: selected ? "28px" : "22px",
        height: selected ? "28px" : "22px",
        boxSizing: "border-box",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        borderRadius: "9999px",
        border: "2px solid var(--surface-card)",
        fontFamily: "var(--ktc-font-sans)",
        fontSize: selected ? "13px" : "11px",
        fontWeight: 700,
        lineHeight: 1,
        color: selected ? "var(--brand-foreground)" : "var(--surface-card)",
        cursor: "pointer",
        backgroundColor: selected ? "var(--brand)" : "var(--text-secondary)",
        boxShadow: selected ? "var(--ktc-marker-selected-shadow)" : "var(--ktc-shadow-elevated)",
        transform: selected ? "translateY(-2px)" : "translateY(0)",
        transition:
          "background-color 150ms ease, transform 150ms ease, box-shadow 150ms ease, width 150ms ease, height 150ms ease",
      }}
    >
      {number}
    </span>
  );
}

function getLngLat(place: DestinationSummary): [number, number] | null {
  const latitude = Number(place.latitude);
  const longitude = Number(place.longitude);
  if (
    !Number.isFinite(latitude) ||
    !Number.isFinite(longitude) ||
    latitude < -90 ||
    latitude > 90 ||
    longitude < -180 ||
    longitude > 180
  ) {
    return null;
  }
  return [longitude, latitude];
}
