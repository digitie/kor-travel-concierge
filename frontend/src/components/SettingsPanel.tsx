"use client";

import type {
  LoginEventSummary,
  RuntimeSettings,
} from "@/lib/api";

import { useSettingsSession } from "@/components/settings-session";
import { AiSearchSettings } from "@kor-travel/ui/ai-search";
import {
  AuthEventSection,
  SettingsBoundary,
  SecretSettingsForm,
  AdminPasswordSection,
  SettingsWorkspace,
  SettingsSection,
  providerKeyField,
  type AuthEventRow,
} from "@kor-travel/ui/settings";
import { AdminAccountsSection, type AdminRoleOption } from "@kor-travel/ui/settings-accounts";
import { ExternalKeysScreen } from "@kor-travel/ui/public-api-keys";
import { ErrorText } from "@kor-travel/ui/request-id-note";
import { useFieldIds } from "@kor-travel/ui/shared-fields";
import { QueryClient, QueryClientProvider, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useState } from "react";

import { withErrorRequestId } from "@/lib/error-request-id";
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
  AI_SEARCH_KEY,
  getAiSearchSettings,
  getProviderKeys,
  getPublicApiKeyUsage,
  getRuntimeSettings,
  listLoginEvents,
  listPublicApiKeys,
  revokePublicApiKey,
  updateAiSearchSettings,
  updateProviderKeys,
  updatePublicApiKey,
  updateRuntimeSettings,
} from "@/lib/api";

// backend `settings_service.AI_PREPROMPT_MAX_LEN`과 동일 상한.
const PREPROMPT_MAX_LEN = 4000;
const RUNTIME_SETTINGS_KEY = ["runtime-settings"] as const;
const PROVIDER_KEYS_KEY = ["provider-keys"] as const;
const PUBLIC_KEYS_KEY = ["public-api-keys"] as const;

// 백엔드가 나눈 권한(ADR-55)을 그대로 적는다. id는 서버의 계정 권한과 같아야 한다.
const ACCOUNT_ROLES: readonly AdminRoleOption[] = [
  { id: "admin", label: "관리자", description: "모든 화면. 계정, 설정, 키 변경과 삭제" },
  { id: "operator", label: "운영자", description: "조회, 수집, 검수, 작업 실행" },
];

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
    <div className="grid min-w-0 gap-4">
      {/* 창에 돌아와도 열린 임시 비밀번호 창이 남도록 세션 경계 밖에 둔다. */}
      {view === "credentials" ? <AdminAccountsSection session={access} roles={ACCOUNT_ROLES} /> : null}
      <SettingsBoundary sessionKey={access.sessionKey} state={access.state}
        errorFallback={<Button variant="outline" onClick={access.retry}>권한 확인 다시 시도</Button>}>
        <CurrentSession value={access.isCurrent}>
          {access.sessionKey && <SessionSettings view={view} sessionKey={access.sessionKey} canEdit={access.isAdmin} />}
        </CurrentSession>
      </SettingsBoundary>
    </div>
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
    return view === "audit" ? <p role="status">로그인과 작업 기록은 관리자만 볼 수 있습니다.</p> : null;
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
  // "비밀번호·키"에서 관리자의 비밀번호는 위의 계정 구역에 있다.
  const ownPassword = view !== "credentials" || !canEdit;
  const query = useQuery({
    queryKey: RUNTIME_SETTINGS_KEY,
    queryFn: getRuntimeSettings,
    enabled: showSettings,
  });
  const settings = showSettings ? query.data : undefined;
  return (
    <SettingsWorkspace sections={{
      // "비밀번호·키"는 계정과 키만 보인다. 일반 설정은 "설정"에 있다.
      general: !view && (
        <SettingsBoundary sessionKey={sessionKey}
          state={settings ? "ready" : query.isError ? "error" : "loading"}
          errorMessage={withErrorRequestId("설정을 불러오지 못했습니다.", query.error)} onRetry={() => void query.refetch()}>
          {settings && <AiEngineSettings settings={settings} canEdit={canEdit} />}
          {settings && <PlaceResearchSettings sessionKey={sessionKey} />}
        </SettingsBoundary>
      ),
      providers: showSettings && <ProviderKeySettings sessionKey={sessionKey} canEdit={canEdit} />,
      credentials: showSettings && (ownPassword || settings) && (
        <>
          {ownPassword ? <AdminPasswordSection sessionKey={sessionKey} title="내 비밀번호" /> : null}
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
  const { data, error, isError, refetch } = useQuery({
    queryKey: AI_SEARCH_KEY,
    queryFn: getAiSearchSettings,
    staleTime: 0,
  });

  if (isError || !data) {
    return (
      <SettingsBoundary sessionKey={sessionKey} state={isError ? "error" : "loading"}
        loadingMessage="심층 조사 설정을 불러오는 중입니다."
        errorMessage={withErrorRequestId("심층 조사 설정을 불러오지 못했습니다.", error)} onRetry={() => void refetch()} />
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
                ? "text-right text-2xs text-destructive"
                : "text-right text-2xs text-text-secondary"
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
  const { data, error, isError, refetch } = useQuery({ queryKey: PROVIDER_KEYS_KEY, queryFn: getProviderKeys });
  if (!data) {
    return (
      <SettingsBoundary sessionKey={sessionKey} state={isError ? "error" : "loading"}
        loadingMessage="제공기관 API 키를 불러오는 중입니다."
        errorMessage={withErrorRequestId("제공기관 API 키를 불러오지 못했습니다.", error)} onRetry={() => void refetch()} />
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

function PublicApiKeySettings({ canEdit }: { canEdit: boolean }) {
  const requireSession = useRequireSession();
  const { data, error, isPending, isError, refetch } = useQuery({ queryKey: PUBLIC_KEYS_KEY, queryFn: listPublicApiKeys });
  // 세션이 바뀐 화면에서 보내지 않는다.
  const guarded = <A extends unknown[], T>(send: (...args: A) => Promise<T>) => async (...args: A) => {
    requireSession(canEdit);
    return send(...args);
  };
  return (
    <ExternalKeysScreen
      keys={data}
      loading={isPending}
      error={isError ? withErrorRequestId("외부에 발급한 키를 불러오지 못했습니다.", error) : null}
      onRetry={() => void refetch()}
      onRefresh={refetch}
      canEdit={canEdit}
      onIssue={guarded(createPublicApiKey)}
      onChange={guarded(updatePublicApiKey)}
      onRevoke={guarded(revokePublicApiKey)}
      loadUsage={getPublicApiKeyUsage}
    />
  );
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
    reason: event.reason,
    client: event.client_ip,
  };
}

function LoginEventSettings({ sessionKey }: { sessionKey: string }) {
  const eventsQuery = useQuery({
    queryKey: ["login-events", "settings", sessionKey],
    queryFn: async () => ({ sessionKey, rows: await listLoginEvents() }),
  });
  const retry = () => void eventsQuery.refetch();
  const errorMessage = withErrorRequestId("로그인 기록을 불러오지 못했습니다.", eventsQuery.error);
  return (
    <SettingsBoundary sessionKey={sessionKey} state={eventsQuery.isError && !eventsQuery.data ? "error" : "ready"}
      errorMessage={errorMessage} onRetry={retry}>
      <AuthEventSection sessionKey={sessionKey} rowsSessionKey={eventsQuery.data?.sessionKey ?? null}
        title="로그인 기록" description="최근 관리자 로그인·로그아웃 20건입니다."
        rows={eventsQuery.data?.rows.flatMap((event) => authEventRow(event) ?? [])}
        loading={eventsQuery.isPending} error={eventsQuery.isError && <ErrorText>{errorMessage}</ErrorText>} onRetry={retry} />
    </SettingsBoundary>
  );
}
