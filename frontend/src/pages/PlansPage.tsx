import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { AlertTriangle, Check, ListChecks, X } from "lucide-react";
import { ApiError, api } from "../lib/api";
import type { AnalysisPlan, PlanRunSummary, PlanStep } from "../lib/types";
import { useCurrentWorkspace } from "../hooks/useWorkspaces";
import { useChatStore } from "../store/chat";
import {
  canonicalPath,
  formatParameters,
  isRunActive,
  runStatusTone,
  statusLabel,
} from "../lib/phase3";
import { formatDate } from "../lib/format";
import { PageCloseLink } from "../components/PageCloseLink";
import { Button } from "../components/ui/Button";
import { Spinner } from "../components/ui/Spinner";
import { InputDialog } from "../components/InputDialog";

const PLAN_TONE: Record<string, string> = {
  proposed:
    "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  approved:
    "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  rejected: "bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-300",
};

function PlanStepCard({ step }: { step: PlanStep }) {
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold">
            {step.index + 1}. {step.display}
          </h3>
          <p className="mono mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
            {step.image}:{step.image_tag}
          </p>
          <p
            className="mono mt-0.5 max-w-[440px] truncate text-[10px] text-slate-400"
            title={step.image_digest}
          >
            {step.image_digest}
          </p>
        </div>
        <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] text-slate-500 dark:bg-slate-800 dark:text-slate-300">
          step {step.id}
        </span>
      </div>

      <p className="mt-2 text-[11px] text-slate-500 dark:text-slate-400">
        Parameters: <span className="mono">{formatParameters(step.parameters)}</span>
      </p>

      <div className="mt-3 grid gap-3 md:grid-cols-2">
        <div>
          <h4 className="text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Resolved inputs
          </h4>
          <ul className="mt-1 space-y-1 text-[11px]">
            {Object.entries(step.input_paths).map(([slot, paths]) => (
              <li key={slot}>
                <span className="font-medium text-slate-700 dark:text-slate-200">
                  {slot}
                </span>
                <ul className="mono ml-3 text-slate-500 dark:text-slate-400">
                  {paths.map((path) => (
                    <li key={path}>{canonicalPath(path)}</li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h4 className="text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Expected outputs
          </h4>
          <ul className="mt-1 space-y-1 text-[11px]">
            {Object.entries(step.outputs).map(([group, paths]) => (
              <li key={group}>
                <span className="font-medium text-slate-700 dark:text-slate-200">
                  {group}
                </span>
                <ul className="mono ml-3 text-slate-500 dark:text-slate-400">
                  {paths.map((path) => (
                    <li key={path}>{canonicalPath(path)}</li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}

/** The chat the plan came from, where the assistant replies when the run ends. */
function ReplyNote({ plan, run }: { plan: AnalysisPlan; run: PlanRunSummary }) {
  const setCurrentConversation = useChatStore((state) => state.setCurrentConversation);
  if (!plan.conversation_id || !run.reply_status || run.status === "cancelled") {
    return null;
  }
  return (
    <p className="mt-2 text-[11px] text-slate-500 dark:text-slate-400">
      {isRunActive(run.status)
        ? "The assistant will reply in the chat when this run ends. "
        : "The assistant replies to this run in the chat. "}
      <Link
        to="/"
        onClick={() => setCurrentConversation(plan.workspace_id, plan.conversation_id)}
        className="font-medium text-emerald-600 underline dark:text-emerald-400"
      >
        Open chat
      </Link>
    </p>
  );
}

function PlanRunProgress({ plan, run }: { plan: AnalysisPlan; run: PlanRunSummary }) {
  const active = isRunActive(run.status);
  const total = Math.max(run.step_count, 1);
  const percent = Math.round((run.steps_completed / total) * 100);

  return (
    <div className="mt-3 rounded-md border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-950/50">
      <div className="flex flex-wrap items-center gap-2">
        {active ? <Spinner className="h-3.5 w-3.5" /> : null}
        <span className="text-xs font-medium">Run {run.id.slice(0, 8)}</span>
        <span
          className={`rounded-full px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide ${runStatusTone(
            run.status,
          )}`}
        >
          {statusLabel(run.status)}
        </span>
        <Link to={`/runs?run=${run.id}`} className="ml-auto text-[11px] font-medium text-emerald-600 underline dark:text-emerald-400">
          Open run
        </Link>
      </div>
      <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
        {run.steps_completed} of {run.step_count} steps completed
        {run.current_step
          ? ` · ${run.current_step} (${statusLabel(run.current_step_status)})`
          : ""}
      </p>
      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
        <div
          className={`h-full rounded-full transition-all ${
            run.status === "failed"
              ? "bg-red-500"
              : run.status === "completed"
                ? "bg-emerald-500"
                : "animate-pulse bg-sky-500"
          }`}
          style={{ width: `${percent}%` }}
        />
      </div>
      {run.error ? (
        <p className="mt-2 text-[11px] text-red-600 dark:text-red-400">
          {run.error}
        </p>
      ) : null}
      <ReplyNote plan={plan} run={run} />
    </div>
  );
}

export function PlansPage() {
  const queryClient = useQueryClient();
  const { current } = useCurrentWorkspace();
  const [searchParams] = useSearchParams();
  const requestedPlan = searchParams.get("plan");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [jsonText, setJsonText] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);
  const [createDetails, setCreateDetails] = useState<unknown>(null);
  const [rejectTarget, setRejectTarget] = useState<AnalysisPlan | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const plans = useQuery({
    queryKey: ["plans", current?.id],
    queryFn: () => api.listPlans(current!.id),
    enabled: Boolean(current),
    refetchInterval: 3000,
  });

  useEffect(() => {
    setSelectedId(null);
    setNotice(null);
    setActionError(null);
  }, [current?.id]);

  useEffect(() => {
    // The cached list from an earlier visit may lack the newest plan, so wait for
    // a fresh one before choosing the default.
    if (!plans.isFetchedAfterMount) return;
    const items = plans.data ?? [];
    if (items.length === 0) {
      if (selectedId !== null) setSelectedId(null);
      return;
    }
    let preferred =
      selectedId && items.some((plan) => plan.id === selectedId)
        ? selectedId
        : null;
    if (!preferred && requestedPlan && items.some((plan) => plan.id === requestedPlan)) {
      preferred = requestedPlan;
    }
    if (!preferred) preferred = items[0].id;
    if (preferred !== selectedId) setSelectedId(preferred);
  }, [plans.data, plans.isFetchedAfterMount, selectedId, requestedPlan]);

  const selected = (plans.data ?? []).find((plan) => plan.id === selectedId) ?? null;

  async function invalidateAll() {
    await queryClient.invalidateQueries({ queryKey: ["plans", current?.id] });
    await queryClient.invalidateQueries({ queryKey: ["runs", current?.id] });
  }

  const approve = useMutation({
    mutationFn: (planId: string) => api.approvePlan(planId),
    onSuccess: async (run) => {
      await invalidateAll();
      setNotice(`Run ${run.id.slice(0, 8)} queued — live progress is shown below.`);
      setActionError(null);
    },
    onError: (error) => {
      setActionError(error.message);
      if (error instanceof ApiError && Array.isArray(error.details)) {
        setActionError(
          `${error.message} ${error.details
            .map((item) => (item as { message?: string }).message)
            .filter(Boolean)
            .join("; ")}`,
        );
      }
    },
  });

  const reject = useMutation({
    mutationFn: ({ planId, reason }: { planId: string; reason: string }) =>
      api.rejectPlan(planId, reason),
    onSuccess: async () => {
      await invalidateAll();
      setRejectTarget(null);
      setNotice("Plan rejected.");
      setActionError(null);
    },
    onError: (error) => setActionError(error.message),
  });

  const create = useMutation({
    mutationFn: () => {
      let payload: unknown;
      try {
        payload = JSON.parse(jsonText);
      } catch {
        throw new Error("The plan is not valid JSON.");
      }
      return api.createPlan(current!.id, payload);
    },
    onSuccess: async (plan) => {
      await invalidateAll();
      setSelectedId(plan.id);
      setShowCreate(false);
      setJsonText("");
      setCreateError(null);
      setCreateDetails(null);
      setNotice("Plan proposed and validated.");
    },
    onError: (error) => {
      setCreateError(error.message);
      setCreateDetails(error instanceof ApiError ? error.details : null);
    },
  });

  if (!current) {
    return (
      <div className="p-6 text-sm text-slate-500 dark:text-slate-400">
        Create a workspace first; plans are workspace-scoped.
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-6xl p-6">
      <div className="mb-5 flex items-start justify-between gap-3">
        <div className="flex items-center gap-2">
          <ListChecks className="h-5 w-5 text-emerald-500" />
          <div>
            <h1 className="text-xl font-semibold tracking-tight">Analysis plans</h1>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Plans are built and validated server-side. Approving queues a run for the
              Runtime Service.
            </p>
          </div>
        </div>
        <PageCloseLink label="Close plans" />
      </div>

      {notice ? (
        <div className="mb-3 flex items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 p-2 text-xs text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
          <Check className="h-3.5 w-3.5" /> {notice}
          <Link to="/runs" className="ml-auto underline">
            Runs
          </Link>
        </div>
      ) : null}
      {actionError ? (
        <div className="mb-3 flex items-start gap-2 rounded-md border border-red-200 bg-red-50 p-2 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          {actionError}
        </div>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
        <aside className="space-y-3">
          <div className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
            <button
              type="button"
              onClick={() => setShowCreate((value) => !value)}
              className="w-full rounded-md border border-dashed border-slate-300 px-2 py-2 text-left text-xs text-slate-500 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-400 dark:hover:bg-slate-800"
            >
              {showCreate ? "Hide plan JSON" : "Propose a plan (JSON) — Phase 3 testing"}
            </button>
            {showCreate ? (
              <div className="mt-2 space-y-2">
                <p className="text-[10px] text-slate-500 dark:text-slate-400">
                  Paste the agent-proposed subset: goal, steps with id,
                  tool_version_id, parameters, inputs. Use file_id values from the
                  workspace. Server-owned fields are stripped.
                </p>
                <textarea
                  value={jsonText}
                  onChange={(event) => setJsonText(event.target.value)}
                  rows={12}
                  spellCheck={false}
                  className="mono w-full rounded border border-slate-300 bg-slate-50 p-2 text-[10px] dark:border-slate-700 dark:bg-slate-950"
                  placeholder={'{\n  "goal": "QC then trim",\n  "steps": []\n}'}
                />
                {createError ? (
                  <p className="text-[11px] text-red-600 dark:text-red-400">
                    {createError}
                  </p>
                ) : null}
                {Array.isArray(createDetails) ? (
                  <ul className="space-y-1 text-[10px] text-red-600 dark:text-red-400">
                    {createDetails.map((item, index) => {
                      const issue = item as {
                        code?: string;
                        message?: string;
                        step_id?: string;
                        slot?: string;
                      };
                      return (
                        <li key={`${issue.code}-${index}`}>
                          {issue.step_id ? `[${issue.step_id}] ` : ""}
                          {issue.slot ? `[${issue.slot}] ` : ""}
                          {issue.message}
                        </li>
                      );
                    })}
                  </ul>
                ) : null}
                <Button
                  size="sm"
                  className="w-full"
                  onClick={() => create.mutate()}
                  disabled={create.isPending || !jsonText.trim()}
                >
                  {create.isPending ? <Spinner /> : null}
                  Validate and propose
                </Button>
              </div>
            ) : null}
          </div>

          {plans.isPending ? (
            <div className="flex h-20 items-center justify-center">
              <Spinner />
            </div>
          ) : plans.isError ? (
            <p className="text-xs text-red-600 dark:text-red-400">
              {plans.error.message}
            </p>
          ) : (plans.data ?? []).length === 0 ? (
            <p className="rounded border border-slate-200 bg-white p-3 text-center text-[11px] text-slate-400 dark:border-slate-800 dark:bg-slate-900">
              No plans yet. Assistant-proposed plans arrive in Phase 4.
            </p>
          ) : (
            <ul className="space-y-1">
              {(plans.data ?? []).map((plan) => (
                <li key={plan.id}>
                  <button
                    type="button"
                    onClick={() => setSelectedId(plan.id)}
                    className={`w-full rounded-md border p-2 text-left ${
                      selectedId === plan.id
                        ? "border-emerald-300 bg-emerald-50/60 dark:border-emerald-900 dark:bg-emerald-950/20"
                        : "border-slate-200 bg-white hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:hover:bg-slate-800"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-xs font-medium">{plan.goal}</span>
                      <span
                        className={`shrink-0 rounded-full px-2 py-0.5 text-[9px] font-medium uppercase ${
                          PLAN_TONE[plan.status] ?? PLAN_TONE.rejected
                        }`}
                      >
                        {statusLabel(plan.status)}
                      </span>
                    </div>
                    <p className="mt-1 text-[10px] text-slate-400">
                      {plan.steps.length} step{plan.steps.length === 1 ? "" : "s"} ·{" "}
                      {formatDate(plan.created_at)}
                      {plan.latest_run
                        ? ` · run ${statusLabel(plan.latest_run.status)} (${plan.latest_run.steps_completed}/${plan.latest_run.step_count})`
                        : ""}
                    </p>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        <main>
          {!selected ? (
            <div className="flex h-64 items-center justify-center rounded-lg border border-dashed border-slate-300 text-xs text-slate-400 dark:border-slate-700">
              Select a plan to review it.
            </div>
          ) : (
            <div className="space-y-3">
              <section className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h2 className="text-sm font-semibold">{selected.goal}</h2>
                    <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                      {selected.steps.length} steps · catalog{" "}
                      <span className="mono">{selected.catalog_revision}</span> ·{" "}
                      {formatDate(selected.created_at)}
                    </p>
                  </div>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-medium uppercase ${
                      PLAN_TONE[selected.status] ?? PLAN_TONE.rejected
                    }`}
                  >
                    {statusLabel(selected.status)}
                  </span>
                </div>

                {selected.latest_run ? (
                  <PlanRunProgress plan={selected} run={selected.latest_run} />
                ) : null}

                {selected.stripped_fields.length > 0 ? (
                  <div className="mt-3 rounded border border-amber-200 bg-amber-50 p-2 text-[11px] text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-300">
                    Stripped server-owned fields:{" "}
                    <span className="mono">{selected.stripped_fields.join(", ")}</span>
                  </div>
                ) : null}

                {selected.status === "proposed" ? (
                  <div className="mt-3 flex gap-2">
                    <Button
                      onClick={() => approve.mutate(selected.id)}
                      disabled={approve.isPending}
                    >
                      {approve.isPending ? <Spinner /> : <Check className="h-4 w-4" />}
                      Approve and queue run
                    </Button>
                    <Button
                      variant="outline"
                      onClick={() => setRejectTarget(selected)}
                    >
                      <X className="h-4 w-4" /> Reject
                    </Button>
                  </div>
                ) : selected.rejection_reason ? (
                  <p className="mt-2 text-[11px] text-slate-500 dark:text-slate-400">
                    Reason: {selected.rejection_reason}
                  </p>
                ) : null}
              </section>

              {selected.steps.map((step) => (
                <PlanStepCard key={step.id} step={step} />
              ))}
            </div>
          )}
        </main>
      </div>

      <InputDialog
        open={Boolean(rejectTarget)}
        title="Reject plan"
        label="Reason"
        confirmLabel="Reject"
        busy={reject.isPending}
        error={actionError}
        onCancel={() => setRejectTarget(null)}
        onSubmit={(reason) => {
          if (rejectTarget) reject.mutate({ planId: rejectTarget.id, reason });
        }}
      />
    </div>
  );
}
