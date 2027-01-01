export interface User {
  id: number;
  username: string;
  first_name: string;
  last_name: string;
  email: string;
}

export interface WorkspaceSettings {
  memory_gb: number;
  cpu: number;
  wall_time_seconds: number;
  agent_instructions: string;
  /** Missing in workspaces from before the setting; it is on by default. */
  reply_after_runs?: boolean;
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
  source?: "local" | "s3";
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
  metadata?: RunReportMetadata | Record<string, never>;
  created_at: string;
}

/** On the "system" message that holds the report of a run for the assistant. */
export interface RunReportMetadata {
  kind?: "run_report";
  run_id: string;
  goal?: string;
  status?: RunStatus;
}

export interface SendTurnResponse {
  conversation: { id: string; title: string };
  user_message: ChatMessage;
  assistant_message: ChatMessage | null;
  turn_status: string;
  error: string | null;
}

export interface Catalog {
  key: string;
  name: string;
  description: string;
  skills: string[];
  tools: string[];
  builtin: boolean;
}

export interface CatalogOverview {
  everything: boolean;
  selected: string[];
  /** Tool slugs the user can use; null when nothing is restricted. */
  allowed_tools: string[] | null;
  core: Catalog;
  catalogs: Catalog[];
}

export interface CatalogItems {
  skills: { name: string; description: string; tools: string[] }[];
  tools: { slug: string; name: string; description: string }[];
}

export type CatalogDraft = Pick<Catalog, "name" | "description" | "skills" | "tools">;

export interface CatalogImportResult {
  key: string;
  name: string;
  missing: { skills: string[]; tools: string[] };
}

export interface ToolImage {
  /** The exact image, by digest. */
  ref: string;
  /** Its readable name, by tag. */
  label: string;
  tools: string[];
  downloaded: boolean;
  size_bytes: number | null;
  removable: boolean;
  download_status: "downloading" | "failed" | null;
  download_error: string;
}

export interface ToolImages {
  images: ToolImage[];
  can_remove: boolean;
}

export interface ToolSlot {
  name: string;
  required?: boolean;
  required_when?: { parameter: string; equals: unknown };
  cardinality: "one" | "many";
  description?: string;
}

export interface ToolOutputGroup {
  name: string;
  cardinality: "one" | "many";
  description?: string;
}

export interface ToolVersion {
  id: string;
  tool_slug: string;
  tool_name: string;
  version: string;
  display_name: string;
  image_repository: string;
  image_tag: string;
  image_digest: string;
  image_ref: string;
  upstream_version: string;
  adapter: string;
  support_status: "available" | "disabled" | "not_integrated";
  parameter_schema: Record<string, unknown>;
  slots: ToolSlot[];
  output_groups: ToolOutputGroup[];
  resources: { memory_gb?: number; cpu?: number; wall_time_seconds?: number };
  network: boolean;
  smoke_command: string[];
  catalog_revision: string;
}

export interface ToolDefinition {
  id: string;
  slug: string;
  name: string;
  category: string;
  description: string;
  versions: ToolVersion[];
}

export interface PlanStep {
  id: string;
  index: number;
  tool_version_id: string;
  tool_slug: string;
  display: string;
  image: string;
  image_tag: string;
  image_digest: string;
  adapter: string;
  parameters: Record<string, unknown>;
  inputs: Record<string, unknown>;
  input_paths: Record<string, string[]>;
  outputs: Record<string, string[]>;
  resources: Record<string, unknown>;
  network: boolean;
}

/** The assistant's automatic reply in the chat when the run ends. */
export type ReplyStatus = "" | "pending" | "started" | "done";

export interface PlanRunSummary {
  id: string;
  status: RunStatus;
  error: string;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  step_count: number;
  steps_completed: number;
  current_step: string;
  current_step_status: string;
  /** Empty when the assistant will not reply to this run. */
  reply_status: ReplyStatus;
}

export interface AnalysisPlan {
  id: string;
  workspace_id: string;
  conversation_id: string | null;
  goal: string;
  status: "proposed" | "approved" | "rejected";
  steps: PlanStep[];
  stripped_fields: string[];
  validation: Record<string, unknown>;
  catalog_revision: string;
  rejection_reason: string;
  created_at: string;
  updated_at: string;
  approved_at: string | null;
  rejected_at: string | null;
  latest_run: PlanRunSummary | null;
}

export type RunStatus =
  | "queued"
  | "running"
  | "validating"
  | "completed"
  | "completed_with_warnings"
  | "failed"
  | "cancelled"
  | "interrupted";

export interface RunStep {
  id: string;
  index: number;
  step_key: string;
  tool_version_id: string;
  tool_display: string;
  status: string;
  parameters: Record<string, unknown>;
  inputs: Record<string, unknown>;
  input_paths: Record<string, string[]>;
  outputs: Record<string, string[]>;
  command: string[];
  resources: Record<string, unknown>;
  network: boolean;
  image_tag: string;
  image_digest: string;
  container_name: string;
  exit_code: number | null;
  validation: { ok?: boolean; checks?: { check: string; ok: boolean; message?: string }[] };
  error: string;
  failure_stage: string;
  log_tail: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface RunReference {
  number: number;
  name: string;
  citation: string;
}

export interface AnalysisRun {
  id: string;
  plan_id: string;
  goal: string;
  workspace_id: string;
  status: RunStatus;
  cancel_requested: boolean;
  error: string;
  failure_stage: string;
  provenance: Record<string, unknown>;
  steps: RunStep[];
  references: RunReference[];
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface RunArtifact {
  id: string;
  run_id: string;
  step_id: string | null;
  file_id: string;
  output_group: string;
  path: string;
  size_bytes: number;
  format: string;
  validation: Record<string, unknown>;
  created_at: string;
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

export interface InferenceModelSettings {
  provider: string | null;
  current: string | null;
  models: string[];
  providers: Record<string, { name: string; models: string[]; default_model: string; api: string }>;
  anthropic_key_configured: boolean;
  can_change: boolean;
  reason: string | null;
}

export interface ChangeInferenceModelResponse extends InferenceModelSettings {
  changed: boolean;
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


export interface S3Settings {
  enabled: boolean;
  bucket: string;
  prefix: string;
  region: string;
  endpoint_url: string;
  access_key_id: string;
  secret_configured: boolean;
  credential_mode: "ui_keys" | "env_keys" | "iam_role";
  force_path_style: boolean;
  source: "ui" | "env";
  override_fields: string[];
  ready: boolean;
  errors: string[];
  vfs_cache_mode: string;
  vfs_cache_max_size: string;
}

export interface S3SettingsUpdate {
  enabled?: boolean;
  bucket?: string;
  prefix?: string;
  region?: string;
  endpoint_url?: string;
  access_key_id?: string;
  secret_access_key?: string;
  force_path_style?: boolean;
  clear_keys?: boolean;
}

export interface S3TestResult {
  ok: boolean;
  message: string;
  bucket?: string;
}

export interface S3MountStatus {
  workspace_id: string;
  workspace_name: string;
  directory_name: string;
  state: string;
  bucket: string;
  prefix: string;
  remote: string;
  pid: number | null;
  error: string;
  started_at: string | null;
  updated_at: string | null;
  mounted: boolean;
}

export interface S3Status {
  updated_at: string | null;
  manager_running: boolean;
  manager_pid: number | null;
  config: S3Settings;
  mounts: S3MountStatus[];
}

export interface FigureArtifact {
  path: string;
  size_bytes: number;
  sha256: string;
  format: string;
  file_url: string;
}

export interface FigureRun {
  id: string;
  revision_id: string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  image_digest: string;
  exit_code: number | null;
  logs: string;
  error: string;
  artifacts: FigureArtifact[];
  published_paths: string[];
  published_at: string | null;
  trusted_preflight: Record<string, unknown>;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface FigureRevisionFile {
  path: string;
  content: string;
  sha256: string;
  size_bytes: number;
}

export interface FigureRevision {
  id: string;
  number: number;
  status: "sealed" | "superseded";
  entrypoint: string;
  interpreter: string;
  validation: Record<string, unknown>;
  image: string;
  limits: Record<string, number>;
  inputs: { path: string; sha256: string; role: string; container_path: string }[];
  created_at: string;
  sealed_at: string;
  files?: FigureRevisionFile[];
  run: FigureRun | null;
}

export interface FigureWorkflow {
  id: string;
  workspace_id: string;
  goal: string;
  status: "draft" | "queued" | "running" | "completed" | "failed";
  last_validation: Record<string, unknown>;
  last_validated_at: string | null;
  created_at: string;
  updated_at: string;
  inputs: { file_id: string; path: string; role: string; size_bytes: number; container_path: string }[];
  revisions: FigureRevision[];
  runs: FigureRun[];
  draft_files?: FigureRevisionFile[];
}

export interface FigureStatus {
  enabled: boolean;
  image_configured: boolean;
}
