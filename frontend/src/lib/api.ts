import type {
  AnalysisPlan,
  AnalysisRun,
  ChangeInferenceModelResponse,
  ChatMessage,
  Conversation,
  DirectoryListing,
  FigureStatus,
  FigureWorkflow,
  FileDetail,
  FileEntry,
  InferenceModelSettings,
  InferenceStatus,
  PreviewResponse,
  RunArtifact,
  S3Settings,
  S3SettingsUpdate,
  S3Status,
  S3TestResult,
  SendTurnResponse,
  SystemStatus,
  CatalogDraft,
  CatalogImportResult,
  CatalogItems,
  CatalogOverview,
  ToolDefinition,
  ToolImages,
  User,
  Workspace,
  WorkspaceSettings,
} from "./types";

export class ApiError extends Error {
  status: number;
  code: string;
  details?: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export interface ConversationExport {
  blob: Blob;
  filename: string;
}

function getCookie(name: string): string | null {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}


async function responseError(response: Response): Promise<ApiError> {
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  const error = (
    payload as { error?: { code?: string; message?: unknown; errors?: unknown } }
  )?.error;
  const message = error?.message ?? response.statusText ?? "Request failed.";
  return new ApiError(
    response.status,
    error?.code ?? "http_error",
    typeof message === "string" ? message : JSON.stringify(message),
    error?.errors,
  );
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = init.method ?? "GET";
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  if (!["GET", "HEAD", "OPTIONS"].includes(method.toUpperCase())) {
    const token = getCookie("csrftoken");
    if (token) headers.set("X-CSRFToken", token);
  }

  const response = await fetch(path, {
    credentials: "include",
    ...init,
    method,
    headers,
  });

  if (!response.ok) {
    throw await responseError(response);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

function json(body: unknown): RequestInit {
  return { method: "POST", body: JSON.stringify(body) };
}

export const api = {
  csrf: () => request<{ csrfToken: string }>("/api/v1/auth/csrf/"),
  me: () => request<{ user: User; csrfToken: string }>("/api/v1/auth/me/"),
  login: (username: string, password: string) =>
    request<{ user: User; csrfToken: string }>(
      "/api/v1/auth/login/",
      json({ username, password }),
    ),
  logout: () => request<void>("/api/v1/auth/logout/", { method: "POST" }),

  listWorkspaces: () => request<Workspace[]>("/api/v1/workspaces/"),
  createWorkspace: (name: string) =>
    request<Workspace>("/api/v1/workspaces/", json({ name })),
  updateWorkspace: (
    id: string,
    body: Partial<{ name: string; is_default: boolean }>,
  ) =>
    request<Workspace>(`/api/v1/workspaces/${id}/`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteWorkspace: (id: string) =>
    request<void>(`/api/v1/workspaces/${id}/`, { method: "DELETE" }),
  updateSettings: (id: string, body: Partial<WorkspaceSettings>) =>
    request<WorkspaceSettings>(`/api/v1/workspaces/${id}/settings/`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  listFiles: (workspaceId: string, path: string) =>
    request<DirectoryListing>(
      `/api/v1/workspaces/${workspaceId}/files/?path=${encodeURIComponent(path)}`,
    ),
  search: (workspaceId: string, query: string) =>
    request<FileEntry[]>(
      `/api/v1/workspaces/${workspaceId}/files/search/?q=${encodeURIComponent(query)}`,
    ),
  preview: (workspaceId: string, fileId: string) =>
    request<PreviewResponse>(
      `/api/v1/workspaces/${workspaceId}/files/${fileId}/content/`,
    ),
  renameFile: (workspaceId: string, fileId: string, name: string) =>
    request<FileDetail>(`/api/v1/workspaces/${workspaceId}/files/${fileId}/`, {
      method: "PATCH",
      body: JSON.stringify({ name }),
    }),
  deleteFile: (workspaceId: string, fileId: string) =>
    request<void>(`/api/v1/workspaces/${workspaceId}/files/${fileId}/`, {
      method: "DELETE",
    }),
  mkdir: (workspaceId: string, path: string) =>
    request<{ path: string }>(`/api/v1/workspaces/${workspaceId}/files/mkdir/`, {
      method: "POST",
      body: JSON.stringify({ path }),
    }),
  deleteDirectory: (workspaceId: string, path: string) =>
    request<{ path: string }>(
      `/api/v1/workspaces/${workspaceId}/files/delete-dir/`,
      { method: "POST", body: JSON.stringify({ path }) },
    ),

  uploadFile: (
    workspaceId: string,
    path: string,
    file: File,
    onProgress?: (fraction: number) => void,
  ) =>
    new Promise<FileDetail>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `/api/v1/workspaces/${workspaceId}/files/upload/`);
      xhr.withCredentials = true;
      const token = getCookie("csrftoken");
      if (token) xhr.setRequestHeader("X-CSRFToken", token);
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable && onProgress) {
          onProgress(event.loaded / event.total);
        }
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          try {
            resolve(JSON.parse(xhr.responseText) as FileDetail);
          } catch {
            reject(new ApiError(xhr.status, "invalid_response", "Invalid server response."));
          }
        } else {
          let message = xhr.statusText || "Upload failed.";
          let code = "http_error";
          try {
            const payload = JSON.parse(xhr.responseText) as {
              error?: { code?: string; message?: unknown };
            };
            if (payload.error?.message) message = String(payload.error.message);
            if (payload.error?.code) code = payload.error.code;
          } catch {
            /* keep defaults */
          }
          reject(new ApiError(xhr.status, code, message));
        }
      };
      xhr.onerror = () => reject(new ApiError(0, "network_error", "Upload failed."));
      const form = new FormData();
      form.append("file", file);
      form.append("path", path);
      xhr.send(form);
    }),

  downloadUrl: (workspaceId: string, fileId: string) =>
    `/api/v1/workspaces/${workspaceId}/files/${fileId}/download/`,

  imagePreviewUrl: (workspaceId: string, fileId: string) =>
    `/api/v1/workspaces/${workspaceId}/files/${fileId}/image/`,

  downloadDirUrl: (workspaceId: string, path: string) =>
    `/api/v1/workspaces/${workspaceId}/files/download-dir/?path=${encodeURIComponent(
      path,
    )}`,

  listConversations: (workspaceId: string, query = "") =>
    request<Conversation[]>(
      `/api/v1/workspaces/${workspaceId}/conversations/${
        query ? `?q=${encodeURIComponent(query)}` : ""
      }`,
    ),
  createConversation: (workspaceId: string, title = "") =>
    request<Conversation>(
      `/api/v1/workspaces/${workspaceId}/conversations/`,
      json({ title }),
    ),
  updateConversation: (workspaceId: string, conversationId: string, title: string) =>
    request<Conversation>(
      `/api/v1/workspaces/${workspaceId}/conversations/${conversationId}/`,
      { method: "PATCH", body: JSON.stringify({ title }) },
    ),
  deleteConversation: (workspaceId: string, conversationId: string) =>
    request<void>(
      `/api/v1/workspaces/${workspaceId}/conversations/${conversationId}/`,
      { method: "DELETE" },
    ),
  listMessages: (workspaceId: string, conversationId: string, limit = 200) =>
    request<ChatMessage[]>(
      `/api/v1/workspaces/${workspaceId}/conversations/${conversationId}/messages/?limit=${limit}`,
    ),
  sendMessage: (workspaceId: string, conversationId: string, content: string) =>
    request<SendTurnResponse>(
      `/api/v1/workspaces/${workspaceId}/conversations/${conversationId}/messages/`,
      json({ content }),
    ),
  regenerate: (workspaceId: string, conversationId: string) =>
    request<SendTurnResponse>(
      `/api/v1/workspaces/${workspaceId}/conversations/${conversationId}/regenerate/`,
      { method: "POST" },
    ),
  exportConversation: async (
    workspaceId: string,
    conversationId: string,
    exportFormat = "pdf",
  ): Promise<ConversationExport> => {
    const response = await fetch(
      `/api/v1/workspaces/${workspaceId}/conversations/${conversationId}/export/?export_format=${encodeURIComponent(
        exportFormat,
      )}`,
      { credentials: "include" },
    );
    if (!response.ok) {
      throw await responseError(response);
    }
    const blob = await response.blob();
    const disposition = response.headers.get("Content-Disposition") ?? "";
    const match = disposition.match(/filename="?([^";]+)"?/i);
    return {
      blob,
      filename:
        match?.[1] ??
        `conversation.${
          { markdown: "md", "markdown-zip": "zip" }[exportFormat] ?? "pdf"
        }`,
    };
  },

  inferenceStatus: () =>
    request<InferenceStatus>("/api/v1/inference/status/"),
  inferenceModel: () =>
    request<InferenceModelSettings>("/api/v1/inference/model/"),
  updateInferenceModel: (model: string, provider?: string, api_key?: string) =>
    request<ChangeInferenceModelResponse>("/api/v1/inference/model/", {
      method: "PUT",
      body: JSON.stringify({
        model,
        ...(provider ? { provider } : {}),
        ...(api_key ? { api_key } : {}),
      }),
    }),
  refreshInferenceModels: () =>
    request<InferenceModelSettings>("/api/v1/inference/model/refresh/", {
      method: "POST",
    }),

  catalogs: () => request<CatalogOverview>("/api/v1/catalogs/"),
  catalogItems: () => request<CatalogItems>("/api/v1/catalogs/items/"),
  selectCatalogs: (everything: boolean, selected: string[]) =>
    request<CatalogOverview>("/api/v1/catalogs/selection/", {
      method: "PUT",
      body: JSON.stringify({ everything, selected }),
    }),
  saveCatalog: (draft: CatalogDraft, key?: string) =>
    request<{ key: string }>(`/api/v1/catalogs/${key ? `${key}/` : ""}`, {
      method: key ? "PUT" : "POST",
      body: JSON.stringify(draft),
    }),
  deleteCatalog: (key: string) =>
    request<void>(`/api/v1/catalogs/${key}/`, { method: "DELETE" }),
  importCatalog: (content: unknown) =>
    request<CatalogImportResult>("/api/v1/catalogs/import/", json(content)),
  catalogExportUrl: (key: string) => `/api/v1/catalogs/${key}/export/`,
  toolImages: () => request<ToolImages>("/api/v1/catalogs/images/"),
  downloadCatalogImages: (key: string) =>
    request<{ queued: string[] }>(`/api/v1/catalogs/${key}/download-images/`, {
      method: "POST",
    }),
  removeImages: (refs: string[]) =>
    request<{ removed: string[]; failed: { ref: string; error: string }[] }>(
      "/api/v1/catalogs/images/",
      { method: "DELETE", body: JSON.stringify({ refs }) },
    ),

  listTools: () => request<ToolDefinition[]>("/api/v1/tools/"),
  validateTool: (versionId: string, workspaceId: string) =>
    request<{ ok: boolean; exit_code?: number; output?: string }>(
      `/api/v1/tools/${versionId}/validate/`,
      json({ workspace_id: workspaceId }),
    ),

  listPlans: (workspaceId: string, conversationId?: string) =>
    request<AnalysisPlan[]>(
      `/api/v1/plans/?workspace_id=${workspaceId}${
        conversationId ? `&conversation_id=${conversationId}` : ""
      }`,
    ),
  getPlan: (planId: string) => request<AnalysisPlan>(`/api/v1/plans/${planId}/`),
  createPlan: (workspaceId: string, plan: unknown) =>
    request<AnalysisPlan>("/api/v1/plans/", json({ workspace_id: workspaceId, plan })),
  approvePlan: (planId: string) =>
    request<AnalysisRun>(`/api/v1/plans/${planId}/approve/`, { method: "POST" }),
  rejectPlan: (planId: string, reason: string) =>
    request<AnalysisPlan>(`/api/v1/plans/${planId}/reject/`, json({ reason })),

  listRuns: (workspaceId: string) =>
    request<AnalysisRun[]>(`/api/v1/runs/?workspace_id=${workspaceId}`),
  getRun: (runId: string) => request<AnalysisRun>(`/api/v1/runs/${runId}/`),
  runLogs: (runId: string) =>
    request<{ run_id: string; logs: { step_id: string; step_key: string; status: string; log_tail: string }[] }>(
      `/api/v1/runs/${runId}/logs/`,
    ),
  runArtifacts: (runId: string) =>
    request<RunArtifact[]>(`/api/v1/runs/${runId}/artifacts/`),
  cancelRun: (runId: string) =>
    request<AnalysisRun>(`/api/v1/runs/${runId}/cancel/`, { method: "POST" }),

  figureStatus: () => request<FigureStatus>("/api/v1/figures/status/"),
  listFigureWorkflows: (workspaceId: string) =>
    request<FigureWorkflow[]>(`/api/v1/figures/workflows/?workspace_id=${workspaceId}`),
  getFigureWorkflow: (workflowId: string) =>
    request<FigureWorkflow>(`/api/v1/figures/workflows/${workflowId}/`),

  systemStatus: () => request<SystemStatus>("/api/v1/system/status/"),

  s3Settings: () => request<S3Settings>("/api/v1/s3/settings/"),
  updateS3Settings: (body: S3SettingsUpdate) =>
    request<S3Settings>("/api/v1/s3/settings/", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  resetS3Settings: () =>
    request<S3Settings>("/api/v1/s3/settings/", { method: "DELETE" }),
  testS3: (body: S3SettingsUpdate) =>
    request<S3TestResult>("/api/v1/s3/test/", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  s3Status: () => request<S3Status>("/api/v1/s3/status/"),
};
