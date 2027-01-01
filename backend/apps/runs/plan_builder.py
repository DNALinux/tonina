"""Server-built, validated analysis plans.

The agent (or any client) may propose only ``goal``, step ``id``,
``tool_version_id``, ``parameters``, and ``inputs``. Everything else — image,
digest, outputs, slot names, paths — is resolved here from the catalog and the
workspace. Violations are stripped and logged.
"""
import logging
import uuid

import jsonschema
from django.db import transaction
from pydantic import BaseModel, ConfigDict, ValidationError

from apps.catalogs.services import allowed_for, turn_on_hint
from apps.files.models import WorkspaceFile
from apps.tool_catalog.models import ToolVersion
from apps.tool_catalog.services import current_revision
from apps.workspaces.services import replies_after_runs
from services.storage import storage

from . import adapters

logger = logging.getLogger(__name__)


class PlanValidationError(Exception):
    def __init__(self, errors: list[dict]):
        super().__init__("Plan validation failed.")
        self.errors = errors


class StepProposal(BaseModel):
    id: str
    tool_version_id: str
    parameters: dict = {}
    inputs: dict = {}
    model_config = ConfigDict(extra="allow")


class PlanProposal(BaseModel):
    goal: str
    steps: list[StepProposal]
    model_config = ConfigDict(extra="allow")


def _error(code: str, message: str, step_id: str | None = None, slot: str | None = None) -> dict:
    payload = {"code": code, "message": message}
    if step_id is not None:
        payload["step_id"] = step_id
    if slot is not None:
        payload["slot"] = slot
    return payload


def _apply_defaults(parameters: dict, schema: dict) -> dict:
    merged = dict(parameters or {})
    for name, prop in (schema.get("properties") or {}).items():
        if name not in merged and "default" in prop:
            merged[name] = prop["default"]
    return merged


def _slot_required(slot: dict, parameters: dict) -> bool:
    if slot.get("required"):
        return True
    condition = slot.get("required_when")
    if condition:
        return parameters.get(condition.get("parameter")) == condition.get("equals")
    return False


def _refs(raw) -> list[dict]:
    if isinstance(raw, dict):
        return [raw]
    if isinstance(raw, list):
        return raw
    raise ValueError("A slot must hold one reference object or a list of them.")


def _resolve_file_ref(ref: dict, workspace, step_id: str, slot: str) -> dict:
    file_id = ref.get("file_id")
    if not file_id:
        raise ValueError("A file reference needs file_id.")
    try:
        file_id = uuid.UUID(str(file_id))
    except (ValueError, TypeError) as exc:
        raise ValueError("file_id is not a valid identifier.") from exc
    file_obj = WorkspaceFile.objects.filter(pk=file_id, workspace=workspace).first()
    if file_obj is None:
        raise ValueError("file_id does not belong to this workspace.")
    if file_obj.lifecycle != WorkspaceFile.Lifecycle.PRESENT:
        raise ValueError("The referenced file is missing from the workspace.")
    if not storage.exists(workspace, file_obj.path):
        raise ValueError("The referenced file no longer exists on disk.")

    hint = ref.get("path")
    if hint:
        from services.paths import normalize_relative_path

        if normalize_relative_path(hint, allow_empty=False) != file_obj.path:
            raise ValueError(
                "The path hint does not match the file's server-resolved path."
            )

    try:
        size_bytes = storage.stat(workspace, file_obj.path).size_bytes
    except Exception as exc:  # noqa: BLE001
        raise ValueError("The referenced file could not be read.") from exc
    return {
        "kind": "file",
        "file_id": str(file_obj.id),
        "path": file_obj.path,
        "size_bytes": size_bytes,
    }


def build_plan(workspace, user, payload: dict) -> dict:
    errors: list[dict] = []
    stripped: list[str] = []

    try:
        proposal = PlanProposal.model_validate(payload)
    except ValidationError as exc:
        for item in exc.errors():
            errors.append(
                _error(
                    "invalid_shape",
                    item.get("msg", "Invalid plan shape."),
                    step_id=None,
                )
            )
        raise PlanValidationError(errors) from exc

    goal = proposal.goal.strip()
    if not goal:
        errors.append(_error("missing_goal", "The plan needs a goal."))
    if not proposal.steps:
        errors.append(_error("no_steps", "The plan needs at least one step."))

    for key in (proposal.model_extra or {}):
        stripped.append(key)

    seen_ids: set[str] = set()
    outputs_by_step: dict[str, dict[str, list[str]]] = {}
    steps: list[dict] = []
    allowed = allowed_for(workspace.owner)

    for index, step in enumerate(proposal.steps):
        step_id = str(step.id).strip()
        if not step_id:
            errors.append(_error("invalid_step_id", "Every step needs an id."))
            continue
        if step_id in seen_ids:
            errors.append(
                _error("duplicate_step_id", "Step ids must be unique.", step_id=step_id)
            )
            continue
        seen_ids.add(step_id)

        for key in (step.model_extra or {}):
            stripped.append(f"steps[{index}].{key}")

        try:
            tool_version_id = uuid.UUID(str(step.tool_version_id))
        except (ValueError, TypeError):
            errors.append(
                _error(
                    "unknown_tool_version",
                    "tool_version_id is not a valid identifier.",
                    step_id=step_id,
                )
            )
            continue
        tool_version = (
            ToolVersion.objects.select_related("tool")
            .filter(pk=tool_version_id)
            .first()
        )
        if tool_version is None:
            errors.append(
                _error(
                    "unknown_tool_version",
                    "Unknown tool_version_id.",
                    step_id=step_id,
                )
            )
            continue
        if not tool_version.is_runnable:
            errors.append(
                _error(
                    "tool_not_runnable",
                    f"{tool_version.display_name} is {tool_version.get_support_status_display().lower()}.",
                    step_id=step_id,
                )
            )
            continue

        if not allowed.tool(tool_version.tool.slug):
            errors.append(
                _error(
                    "tool_disabled",
                    f"{tool_version.display_name} is off. "
                    f"{turn_on_hint(workspace.owner, tool=tool_version.tool.slug)}",
                    step_id=step_id,
                )
            )
            continue

        schema = tool_version.parameter_schema or {
            "type": "object",
            "additionalProperties": False,
            "properties": {},
        }
        parameters = _apply_defaults(step.parameters, schema)
        try:
            jsonschema.validate(parameters, schema)
        except jsonschema.ValidationError as exc:
            where = ".".join(str(part) for part in exc.absolute_path) or "parameters"
            errors.append(
                _error(
                    "invalid_parameter",
                    f"{where}: {exc.message}",
                    step_id=step_id,
                )
            )
            continue

        slots = {slot["name"]: slot for slot in (tool_version.slots or [])}
        extra_slots = set(step.inputs) - set(slots)
        if extra_slots:
            for slot in sorted(extra_slots):
                errors.append(
                    _error(
                        "unknown_slot",
                        f"Unknown input slot {slot!r}.",
                        step_id=step_id,
                        slot=slot,
                    )
                )
            continue

        resolved_inputs: dict[str, list[dict]] = {}
        input_paths: dict[str, list[str]] = {}
        step_ok = True

        for slot_name, slot in slots.items():
            raw = step.inputs.get(slot_name)
            required = _slot_required(slot, parameters)
            if raw is None:
                if required:
                    errors.append(
                        _error(
                            "missing_slot",
                            f"Required input slot {slot_name!r} is missing.",
                            step_id=step_id,
                            slot=slot_name,
                        )
                    )
                    step_ok = False
                continue

            try:
                refs = _refs(raw)
            except ValueError as exc:
                errors.append(
                    _error("invalid_slot", str(exc), step_id=step_id, slot=slot_name)
                )
                step_ok = False
                continue

            paths: list[str] = []
            resolved: list[dict] = []
            for ref in refs:
                if not isinstance(ref, dict):
                    errors.append(
                        _error(
                            "invalid_reference",
                            "Each reference must be an object.",
                            step_id=step_id,
                            slot=slot_name,
                        )
                    )
                    step_ok = False
                    continue
                if "file_id" in ref and "from_step" in ref:
                    errors.append(
                        _error(
                            "ambiguous_reference",
                            "A reference is either a file or a step output, not both.",
                            step_id=step_id,
                            slot=slot_name,
                        )
                    )
                    step_ok = False
                    continue
                if "file_id" in ref:
                    try:
                        resolved_ref = _resolve_file_ref(
                            ref, workspace, step_id, slot_name
                        )
                    except ValueError as exc:
                        errors.append(
                            _error(
                                "unresolved_file",
                                str(exc),
                                step_id=step_id,
                                slot=slot_name,
                            )
                        )
                        step_ok = False
                        continue
                    resolved.append(resolved_ref)
                    paths.append(resolved_ref["path"])
                elif "from_step" in ref:
                    source = str(ref.get("from_step"))
                    output_name = str(ref.get("output") or "")
                    if source not in outputs_by_step:
                        errors.append(
                            _error(
                                "invalid_step_reference",
                                f"Step {source!r} must be an earlier step.",
                                step_id=step_id,
                                slot=slot_name,
                            )
                        )
                        step_ok = False
                        continue
                    if output_name not in outputs_by_step[source]:
                        errors.append(
                            _error(
                                "unknown_output_group",
                                f"Step {source!r} does not produce {output_name!r}.",
                                step_id=step_id,
                                slot=slot_name,
                            )
                        )
                        step_ok = False
                        continue
                    group_paths = outputs_by_step[source][output_name]
                    if not group_paths:
                        errors.append(
                            _error(
                                "empty_output_group",
                                f"Step {source!r} produced no paths for {output_name!r}.",
                                step_id=step_id,
                                slot=slot_name,
                            )
                        )
                        step_ok = False
                        continue
                    resolved.append(
                        {
                            "kind": "step_output",
                            "from_step": source,
                            "output": output_name,
                            "paths": list(group_paths),
                        }
                    )
                    paths.extend(group_paths)
                else:
                    errors.append(
                        _error(
                            "invalid_reference",
                            "A reference needs file_id or from_step/output.",
                            step_id=step_id,
                            slot=slot_name,
                        )
                    )
                    step_ok = False

            cardinality = slot.get("cardinality", "one")
            if step_ok and cardinality == "one" and len(paths) != 1:
                errors.append(
                    _error(
                        "cardinality",
                        f"Slot {slot_name!r} requires exactly one path.",
                        step_id=step_id,
                        slot=slot_name,
                    )
                )
                step_ok = False
            if step_ok and cardinality == "many" and len(paths) < 1:
                errors.append(
                    _error(
                        "cardinality",
                        f"Slot {slot_name!r} requires at least one path.",
                        step_id=step_id,
                        slot=slot_name,
                    )
                )
                step_ok = False

            resolved_inputs[slot_name] = resolved
            input_paths[slot_name] = paths

        if not step_ok:
            continue

        try:
            outputs = adapters.compute_outputs(
                tool_version.adapter, parameters, input_paths, workspace=workspace
            )
        except adapters.AdapterError as exc:
            errors.append(
                _error("output_contract", str(exc), step_id=step_id)
            )
            continue

        declared = {
            group["name"]: group for group in (tool_version.output_groups or [])
        }
        if set(outputs) != set(declared):
            errors.append(
                _error(
                    "output_contract",
                    f"Adapter outputs {sorted(outputs)} do not match the catalog groups {sorted(declared)}.",
                    step_id=step_id,
                )
            )
            continue
        for name, paths in outputs.items():
            cardinality = declared[name].get("cardinality", "one")
            if cardinality == "one" and len(paths) != 1:
                errors.append(
                    _error(
                        "output_cardinality",
                        f"Output group {name!r} requires exactly one path.",
                        step_id=step_id,
                    )
                )
                step_ok = False
            if cardinality == "many" and not paths:
                errors.append(
                    _error(
                        "output_cardinality",
                        f"Output group {name!r} requires at least one path.",
                        step_id=step_id,
                    )
                )
                step_ok = False
            roots = adapters.output_roots(tool_version.adapter)
            for path in paths:
                if not any(path.startswith(f"{root}/") for root in roots):
                    errors.append(
                        _error(
                            "output_outside_allowed_root",
                            "Declared outputs must live under "
                            + " or ".join(f"{root}/" for root in roots)
                            + ".",
                            step_id=step_id,
                        )
                    )
                    step_ok = False
        if not step_ok:
            continue

        outputs_by_step[step_id] = outputs
        steps.append(
            {
                "id": step_id,
                "index": index,
                "tool_version_id": str(tool_version.id),
                "tool_slug": tool_version.tool.slug,
                "display": tool_version.display_name,
                "image": tool_version.image_repository,
                "image_tag": tool_version.image_tag,
                "image_digest": tool_version.image_digest,
                "adapter": tool_version.adapter,
                "parameters": parameters,
                "inputs": resolved_inputs,
                "input_paths": input_paths,
                "outputs": outputs,
                "resources": tool_version.resources,
                "network": tool_version.network,
            }
        )

    if errors:
        raise PlanValidationError(errors)

    if stripped:
        logger.warning("Stripped server-owned plan fields: %s", stripped)

    return {
        "goal": goal,
        "steps": steps,
        "stripped_fields": stripped,
        "validation": {"ok": True, "errors": [], "warnings": []},
        "catalog_revision": current_revision(),
    }


def revalidate_plan(plan) -> list[dict]:
    """Approve-time re-resolution. Returns a list of specific errors."""
    errors: list[dict] = []
    for step in plan.steps:
        step_id = step.get("id")
        tool_version = ToolVersion.objects.filter(
            pk=step.get("tool_version_id")
        ).first()
        if tool_version is None or not tool_version.is_runnable:
            errors.append(
                _error(
                    "tool_unavailable",
                    "The tool version is no longer available; re-propose the plan.",
                    step_id=step_id,
                )
            )
            continue
        for slot_name, refs in (step.get("inputs") or {}).items():
            for ref in refs:
                if ref.get("kind") != "file":
                    continue
                file_obj = WorkspaceFile.objects.filter(
                    pk=ref.get("file_id"), workspace=plan.workspace
                ).first()
                if file_obj is None or file_obj.lifecycle != WorkspaceFile.Lifecycle.PRESENT:
                    errors.append(
                        _error(
                            "file_missing",
                            "An input file is missing; re-propose with current files.",
                            step_id=step_id,
                            slot=slot_name,
                        )
                    )
                    continue
                if not storage.exists(plan.workspace, file_obj.path):
                    errors.append(
                        _error(
                            "file_missing",
                            "An input file no longer exists on disk; re-propose.",
                            step_id=step_id,
                            slot=slot_name,
                        )
                    )
                    continue
                actual_size = storage.stat(plan.workspace, file_obj.path).size_bytes
                if file_obj.path != ref.get("path") or actual_size != ref.get("size_bytes"):
                    errors.append(
                        _error(
                            "file_changed",
                            "An input file was renamed or changed size; re-propose with current files.",
                            step_id=step_id,
                            slot=slot_name,
                        )
                    )
    return errors


def create_plan(workspace, user, payload: dict, conversation=None):
    from .models import AnalysisPlan

    built = build_plan(workspace, user, payload)
    return AnalysisPlan.objects.create(
        workspace=workspace,
        user=user,
        conversation=conversation,
        goal=built["goal"],
        steps=built["steps"],
        agent_payload=payload,
        stripped_fields=built["stripped_fields"],
        validation=built["validation"],
        catalog_revision=built["catalog_revision"],
        status=AnalysisPlan.Status.PROPOSED,
    )


def approve_plan(plan, user):
    from .models import AnalysisRun, RunStep

    errors = revalidate_plan(plan)
    if errors:
        raise PlanValidationError(errors)
    if plan.status != plan.Status.PROPOSED:
        raise PlanValidationError(
            [_error("not_proposed", "Only a proposed plan can be approved.")]
        )

    with transaction.atomic():
        run = AnalysisRun.objects.create(
            plan=plan,
            workspace=plan.workspace,
            user=user,
            status=AnalysisRun.Status.QUEUED,
            reply_status=(
                AnalysisRun.Reply.PENDING
                if plan.conversation_id and replies_after_runs(plan.workspace)
                else AnalysisRun.Reply.NONE
            ),
            provenance={
                "plan_id": str(plan.id),
                "goal": plan.goal,
                "catalog_revision": plan.catalog_revision,
                "workspace_id": str(plan.workspace_id),
                "user_id": user.id,
                "steps": [],
            },
        )
        for step in plan.steps:
            tool_version = ToolVersion.objects.get(pk=step["tool_version_id"])
            RunStep.objects.create(
                run=run,
                index=step["index"],
                step_key=step["id"],
                tool_version=tool_version,
                parameters=step["parameters"],
                inputs=step["inputs"],
                input_paths=step["input_paths"],
                outputs=step["outputs"],
                resources=step["resources"],
                network=step["network"],
                image_tag=step["image_tag"],
                image_digest=step["image_digest"],
            )
        plan.status = plan.Status.APPROVED
        plan.approved_at = run.created_at
        plan.save(update_fields=["status", "approved_at", "updated_at"])

    return run
