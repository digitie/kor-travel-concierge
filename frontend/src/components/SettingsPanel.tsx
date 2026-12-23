"use client";

import type {
  LoginEventSummary,
  PublicApiKeySummary,
  RuntimeSettings,
} from "@/lib/api";

import { useSettingsSession } from "@/components/settings-session";
import { AiSearchSettings } from "@kor-travel/ui/ai-search";
import {
  AuthEventSection,
  SettingsBoundary,
  PublicApiKeyPanel,
  SecretSettingsForm,
  AdminPasswordSection,
  SettingsWorkspace,
  SettingsSection,
  providerKeyField,
  type AuthEventRow,
  type PublicApiKeyRow,
} from "@kor-travel/ui/settings";
import { useFieldIds } from "@kor-travel/ui/shared-fields";
import { QueryClient, QueryClientProvider, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useState } from "react";

import { AdminAuditHistory } from "@/components/StatusDashboard";
import { HelpTip } from "@/components/HelpTip";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { Button } from "@/components/ui/button";
import {
  ApiRequestError,
  createPublicApiKey,
  getAiSearchSettings,
  getProviderKeys,
  getRuntimeSettings,
  listLoginEvents,
  listPublicApiKeys,
  revokePublicApiKey,
  updateAiSearchSettings,
  updateProviderKeys,
  updateRuntimeSettings,
} from "@/lib/api";

const PUBLIC_KEY_SCOPES = [
  { value: "read", label: "읽기 전용" },
  { value: "admin", label: "관리자" },
] as const;

// backend `settings_service.AI_PREPROMPT_MAX_LEN`과 동일 상한.
const PREPROMPT_MAX_LEN = 4000;
const RUNTIME_SETTINGS_KEY = ["runtime-settings"] as const;
const PROVIDER_KEYS_KEY = ["provider-keys"] as const;
const PUBLIC_KEYS_KEY = ["public-api-keys"] as const;
const AI_SEARCH_KEY = ["ai-search-settings"] as const;

type SettingsView = { view?: "audit" | "credentials" };

const CurrentSession = createContext<() => boolean>(() => false);

function useRequireSession() {
  const isCurrent = useContext(CurrentSession);
  return (allowed: boolean) => {
    if (!allowed || !isCurrent()) throw new Error("세션이 만료되었습니다.");
  };
}

export function SettingsPanel({ view }: SettingsView = {}) {
  const access = useSettingsSession();
  return (
    <SettingsBoundary sessionKey={access.sessionKey} state={access.state}
      errorFallback={<Button variant="outline" onClick={access.retry}>권한 확인 다시 시도</Button>}>
      <CurrentSession value={access.isCurrent}>
        {access.sessionKey && <SessionSettings view={view} sessionKey={access.sessionKey} canEdit={access.isAdmin} />}
      </CurrentSession>
    </SettingsBoundary>
  );
}

// 공용 대시보드의 감사 기록까지 같은 경계에 둔다. 계정·역할이 바뀌면 이전 캐시와 저장 응답을 재사용하지 않는다.
function SessionSettings({ view, sessionKey, canEdit }: SettingsView & { sessionKey: string; canEdit: boolean }) {
  const parent = useQueryClient();
  const [client] = useState(() => new QueryClient({ defaultOptions: parent.getDefaultOptions() }));
  return (
    <QueryClientProvider client={client}>
      <SettingsContent view={view} sessionKey={sessionKey} canEdit={canEdit} />
    </QueryClientProvider>
  );
}

function auditSection(view: SettingsView["view"], canEdit: boolean, sessionKey: string) {
  if (view === "credentials") return null;
  if (!canEdit) {
    return view === "audit" ? <p role="status">로그인 기록은 관리자만 볼 수 있습니다.</p> : null;
  }
  return (
    <>
      <LoginEventSettings sessionKey={sessionKey} />
      {view === "audit" ? <AdminAuditHistory /> : null}
    </>
  );
}

function SettingsContent({ view, sessionKey, canEdit }: SettingsView & { sessionKey: string; canEdit: boolean }) {
  // 감사 전용 URL에서는 일반 설정이나 키를 요청하지 않는다.
  const showSettings = view !== "audit";
  const query = useQuery({
    queryKey: RUNTIME_SETTINGS_KEY,
    queryFn: getRuntimeSettings,
    enabled: showSettings,
  });
  const settings = showSettings ? query.data : undefined;
  return (
    <SettingsWorkspace sections={{
      general: showSettings && (
        <SettingsBoundary sessionKey={sessionKey}
          state={settings ? "ready" : query.isError ? "error" : "loading"}
          onRetry={() => void query.refetch()}>
          {settings && <AiEngineSettings settings={settings} canEdit={canEdit} />}
          {settings && <PlaceResearchSettings sessionKey={sessionKey} />}
        </SettingsBoundary>
      ),
      providers: showSettings && <ProviderKeySettings sessionKey={sessionKey} canEdit={canEdit} />,
      credentials: showSettings && (canEdit || settings) && (
        <>
          {canEdit ? <AdminPasswordSection sessionKey={sessionKey} /> : null}
          {settings && <PublicApiKeySettings canEdit={canEdit} />}
        </>
      ),
      audit: auditSection(view, canEdit, sessionKey),
    }} />
  );
}

function PlaceResearchSettings({ sessionKey }: { sessionKey: string }) {
  const requireSession = useRequireSession();
  const queryClient = useQueryClient();
  const { data, isError, refetch } = useQuery({
    queryKey: AI_SEARCH_KEY,
    queryFn: getAiSearchSettings,
    staleTime: 0,
  });

  if (isError || !data) {
    return (
      <SettingsBoundary sessionKey={sessionKey} state={isError ? "error" : "loading"}
        loadingMessage="심층 조사 설정을 불러오는 중입니다."
        errorMessage="심층 조사 설정을 불러오지 못했습니다." onRetry={() => void refetch()} />
    );
  }

  return (
    <AiSearchSettings
      value={{ model: data.model }}
      models={data.models}
      canEdit={data.can_edit}
      onSave={async (config) => {
        requireSession(data.can_edit);
        const saved = await updateAiSearchSettings(config);
        await queryClient.cancelQueries({ queryKey: AI_SEARCH_KEY });
        queryClient.setQueryData(AI_SEARCH_KEY, saved);
      }}
    />
  );
}

function AiEngineSettings({ settings, canEdit }: { settings: RuntimeSettings; canEdit: boolean }) {
  const requireSession = useRequireSession();
  const queryClient = useQueryClient();
  const [engineEdit, setEngineEdit] = useState<string | null>(null);
  const [prepromptEdit, setPrepromptEdit] = useState<string | null>(null);
  const engine = engineEdit ?? settings.gemini_engine_version ?? "";
  const preprompt = prepromptEdit ?? settings.ai_preprompt ?? "";
  const prepromptTooLong = preprompt.length > PREPROMPT_MAX_LEN;
  const engineIds = useFieldIds("ai-engine-select");
  const promptIds = useFieldIds("settings-preprompt");

  const mutation = useMutation({
    mutationFn: () => {
      requireSession(canEdit);
      return updateRuntimeSettings({ gemini_engine_version: engine, ai_preprompt: preprompt });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: RUNTIME_SETTINGS_KEY });
      queryClient.invalidateQueries({ queryKey: AI_SEARCH_KEY });
      setEngineEdit(null);
      setPrepromptEdit(null);
    },
  });

  return (
    <SettingsSection
      title="AI 엔진"
      description="저장 즉시 다음 작업부터 적용됩니다."
      save={
        canEdit
          ? {
              onSave: () => mutation.mutate(),
              pending: mutation.isPending,
              disabled: prepromptTooLong,
              disabledReason: `사전 프롬프트는 ${PREPROMPT_MAX_LEN.toLocaleString()}자 이하로 줄여 주세요.`,
              notice: mutation.error
                ? { tone: "error", message: mutation.error.message }
                : mutation.isSuccess
                  ? { tone: "success", message: "저장했습니다." }
                  : null,
            }
          : undefined
      }
    >
      <div className="flex min-w-0 flex-col gap-5">
        <Field>
          <FieldLabel htmlFor={engineIds.fieldId}>AI 엔진</FieldLabel>
          <Select
            value={engine}
            disabled={!canEdit}
            onValueChange={(value) => setEngineEdit(value ?? "")}
          >
            <SelectTrigger id={engineIds.fieldId} aria-describedby={engineIds.hintId} className="w-full">
              <SelectValue>{engine || "선택"}</SelectValue>
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                {settings.gemini_engine_options.map((option) => (
                  <SelectItem key={option} value={option}>
                    {option}
                  </SelectItem>
                ))}
              </SelectGroup>
            </SelectContent>
          </Select>
          <FieldDescription id={engineIds.hintId}>
            기본값: {settings.gemini_engine_default}
          </FieldDescription>
        </Field>

        <Field data-invalid={prepromptTooLong}>
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor={promptIds.fieldId}>AI 사전 프롬프트</FieldLabel>
            <HelpTip>
              모든 AI 호출 프롬프트 앞에 붙는 지시문입니다. 말투·판단 기준·출력
              형식 같은 공통 규칙을 적어 두면 검색어 보정, POI 추출, 카테고리
              제안에 함께 적용됩니다.
            </HelpTip>
          </div>
          <Textarea
            id={promptIds.fieldId}
            aria-describedby={promptIds.hintId}
            className="min-h-44"
            aria-invalid={prepromptTooLong}
            readOnly={!canEdit}
            value={preprompt}
            onChange={(event) => setPrepromptEdit(event.target.value)}
          />
          <p
            id={promptIds.hintId}
            className={
              prepromptTooLong
                ? "text-right text-[12px] text-destructive"
                : "text-right text-[12px] text-text-secondary"
            }
          >
            {preprompt.length.toLocaleString()} /{" "}
            {PREPROMPT_MAX_LEN.toLocaleString()}자
          </p>
        </Field>
      </div>
    </SettingsSection>
  );
}

// 서버가 거절한 이유 가운데 아는 것만 옮긴다. 응답 원문은 보이지 않는다.
const PROVIDER_KEY_MESSAGES: Record<string, string> = {
  INVALID_PROVIDER_KEY: "키는 공백 없는 영문·숫자·기호 8~1,024자로 입력해 주세요.",
  SECRET_KEY_MISSING: "서버에 암호화 키가 없어 저장할 수 없습니다. 운영자에게 알려 주세요.",
  PROVIDER_KEYS_BUSY: "다른 곳에서 키를 바꾸는 중입니다. 잠시 후 다시 시도해 주세요.",
  PROVIDER_KEYS_UNAVAILABLE: "DB에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.",
};

function providerKeyMessage(error: unknown): string | null {
  const code = error instanceof ApiRequestError && (error.body as { code?: unknown } | null)?.code;
  return typeof code === "string" ? (PROVIDER_KEY_MESSAGES[code] ?? null) : null;
}

function ProviderKeySettings({ sessionKey, canEdit }: { sessionKey: string; canEdit: boolean }) {
  const requireSession = useRequireSession();
  const queryClient = useQueryClient();
  const { data, isError, refetch } = useQuery({ queryKey: PROVIDER_KEYS_KEY, queryFn: getProviderKeys });
  if (!data) {
    return (
      <SettingsBoundary sessionKey={sessionKey} state={isError ? "error" : "loading"}
        loadingMessage="제공기관 API 키를 불러오는 중입니다."
        errorMessage="제공기관 API 키를 불러오지 못했습니다." onRetry={() => void refetch()} />
    );
  }
  const change = async (values: Record<string, string | null>) => {
    requireSession(canEdit);
    const saved = await updateProviderKeys(values);
    await queryClient.cancelQueries({ queryKey: PROVIDER_KEYS_KEY });
    queryClient.setQueryData(PROVIDER_KEYS_KEY, saved);
  };
  return (
    <SecretSettingsForm
      title="제공기관 API 키"
      description="값은 암호화해 저장하고 저장 후 화면에 표시되지 않습니다. 비워 두면 기존 값을 유지합니다. 바꾼 값은 30초 안에 모든 작업에 적용됩니다."
      canEdit={canEdit && data.writable}
      readOnlyNotice={canEdit ? "서버에 암호화 키가 없어 API 키를 저장할 수 없습니다. 운영자에게 알려 주세요." : undefined}
      fields={data.provider_keys.map(providerKeyField)}
      onSave={change}
      onClear={canEdit ? (key) => change({ [key]: null }) : undefined}
      errorMessage={providerKeyMessage}
    />
  );
}

function publicKeyRow(item: PublicApiKeySummary): PublicApiKeyRow {
  return {
    id: String(item.id),
    label: item.label,
    keyHint: item.key_hint,
    state: item.state === "active" ? "active" : "revoked",
    createdAt: item.created_at,
    revokedAt: item.revoked_at,
    scope: item.scope,
  };
}

function PublicApiKeySettings({ canEdit }: { canEdit: boolean }) {
  const requireSession = useRequireSession();
  const queryClient = useQueryClient();
  const keysQuery = useQuery({ queryKey: PUBLIC_KEYS_KEY, queryFn: listPublicApiKeys });
  return (
    <PublicApiKeyPanel
      title="공개 API 키"
      description={
        <>
          외부 소비자에는 공급 API만 허용하는 읽기 전용 키를, 운영 자동화에만 관리자 키를 발급합니다.
          read 키는 X-API-Key header(호환용 key query 포함)로, 관리자 키는 header로만 전달합니다.
          관리자 키가 유출되면 수집·설정·삭제를 포함한 비관리자-proxy API가 노출되니 꼭 필요할 때만 발급하세요.
          원문 키는 생성 직후 한 번만 표시됩니다.
        </>
      }
      keys={keysQuery.data?.map(publicKeyRow)}
      loading={keysQuery.isPending}
      error={keysQuery.isError}
      onRetry={() => void keysQuery.refetch()}
      canEdit={canEdit}
      scopeOptions={PUBLIC_KEY_SCOPES}
      defaultScope="read"
      onCreate={async ({ label, scope }) => {
        requireSession(canEdit);
        const created = await createPublicApiKey(
          label,
          scope === "admin" ? "admin" : "read",
        );
        await queryClient.invalidateQueries({ queryKey: PUBLIC_KEYS_KEY });
        return { key: created.key };
      }}
      onRevoke={async (id) => {
        requireSession(canEdit);
        await revokePublicApiKey(Number(id));
        await queryClient.invalidateQueries({ queryKey: PUBLIC_KEYS_KEY });
      }}
    />
  );
}

/** 로그인 기록의 사유. 표에 없는 값은 원문을 그대로 보인다. */
const AUTH_EVENT_REASONS: Record<string, string> = {
  authenticated: "로그인함",
  user_logout: "로그아웃함",
  invalid_credentials: "아이디나 비밀번호가 틀림",
  rate_limited: "시도 횟수를 넘음",
  misconfigured: "로그인 설정이 없거나 잘못됨",
  session_state_unavailable: "세션 상태를 확인하지 못함",
  password_state_unavailable: "비밀번호 저장소를 읽지 못함",
  rate_limit_unavailable: "시도 횟수를 확인하지 못함",
  invalid_origin: "다른 출처의 요청",
  invalid_json: "요청 형식이 잘못됨",
  body_too_large: "요청이 너무 큼",
};

function authEventReason(reason: string | null | undefined) {
  if (!reason) return reason;
  const dropped = /^records_dropped\.(\d+)$/.exec(reason);
  if (dropped) return `기록을 줄임(${dropped[1]}건)`;
  return Object.hasOwn(AUTH_EVENT_REASONS, reason) ? AUTH_EVENT_REASONS[reason] : reason;
}

function authEventRow(event: LoginEventSummary): AuthEventRow | null {
  if (event.event_type !== "login" && event.event_type !== "logout") return null;
  return {
    id: String(event.id),
    at: event.created_at,
    type: event.event_type,
    // 기존 `succeeded·failed·denied` 중 성공만 success다.
    outcome: event.outcome === "succeeded" ? "success" : "failure",
    username: event.attempted_username,
    reason: authEventReason(event.reason),
    client: event.client_ip,
  };
}

function LoginEventSettings({ sessionKey }: { sessionKey: string }) {
  const eventsQuery = useQuery({
    queryKey: ["login-events", "settings", sessionKey],
    queryFn: async () => ({ sessionKey, rows: await listLoginEvents() }),
  });
  const retry = () => void eventsQuery.refetch();
  return (
    <SettingsBoundary sessionKey={sessionKey} state={eventsQuery.isError && !eventsQuery.data ? "error" : "ready"}
      errorMessage="로그인 기록을 불러오지 못했습니다." onRetry={retry}>
      <AuthEventSection sessionKey={sessionKey} rowsSessionKey={eventsQuery.data?.sessionKey ?? null}
        title="로그인 기록" description="최근 관리자 로그인·로그아웃 20건입니다."
        rows={eventsQuery.data?.rows.flatMap((event) => authEventRow(event) ?? [])}
        loading={eventsQuery.isPending} error={eventsQuery.isError} onRetry={retry} />
    </SettingsBoundary>
  );
}
