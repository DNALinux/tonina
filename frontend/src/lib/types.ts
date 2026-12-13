export interface User {
  id: number;
  username: string;
  first_name: string;
  last_name: string;
  email: string;
}

export interface WorkspaceSettings {
  enabled_tool_ids: string[];
  memory_gb: number;
  cpu: number;
  wall_time_seconds: number;
  agent_instructions: string;
}

export interface Workspace {
  id: string;
  name: string;
  is_default: boolean;
  settings: WorkspaceSettings;
  file_count: number;
  created_at: string;
  updated_at: string;
}

export interface FileEntry {
  file_id: string | null;
  path: string;
  name: string;
  kind: "file" | "dir";
  size_bytes: number;
  lifecycle?: "present" | "missing" | null;
  canonical_path: string;
  modified_at?: string | null;
}

export interface DirectoryListing {
  path: string;
  relative_path: string;
  entries: FileEntry[];
}

export interface FileDetail {
  file_id: string;
  path: string;
  name: string;
  size_bytes: number;
  lifecycle: string;
  canonical_path: string;
  created_at: string;
  updated_at: string;
}

export interface PreviewResponse {
  file_id: string;
  path: string;
  name: string;
  canonical_path: string;
  content: string;
  truncated: boolean;
  size_bytes: number;
}

export interface Conversation {
  id: string;
  title: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export type MessageRole = "user" | "assistant" | "system";
export type MessageStatus = "streaming" | "complete" | "failed" | "cancelled";

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  status: MessageStatus;
  model?: string;
  usage?: Record<string, unknown>;
  error?: string;
  created_at: string;
}

export interface SendTurnResponse {
  conversation: { id: string; title: string };
  user_message: ChatMessage;
  assistant_message: ChatMessage | null;
  turn_status: string;
  error: string | null;
}

export interface InferenceStatus {
  hermes: {
    configured: boolean;
    reachable: boolean;
    version: string | null;
    model_alias: string | null;
    model: string | null;
    provider: string | null;
    error: string | null;
  };
  ollama: {
    reachable: boolean;
    version: string | null;
    local_model: boolean;
    served: boolean;
    tool_calling: boolean | null;
    model_kind: "local" | "ollama-hosted" | "remote-or-not-pulled" | "unknown";
    error: string | null;
  };
  chat: { ready: boolean; reason: string | null };
}

export interface SystemStatus {
  app_version: string;
  django_version: string;
  python_version: string;
  debug: boolean;
  server_time: string;
  database: {
    engine: string;
    journal_mode: string | null;
    size_bytes: number | null;
  };
  storage: {
    workspace_root_configured: boolean;
    workspace_root_exists: boolean;
  };
  workspaces: number;
  files: { present: number; missing: number };
}
