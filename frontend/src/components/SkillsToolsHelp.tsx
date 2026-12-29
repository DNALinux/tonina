import { useId, useState } from "react";
import { CircleQuestionMark } from "lucide-react";

/** A question mark that explains skills and tools in place when clicked. */
export function SkillsToolsHelp() {
  const [open, setOpen] = useState(false);
  const id = useId();

  return (
    <div className="text-xs">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
        className="inline-flex items-center gap-1.5 rounded text-emerald-700 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 dark:text-emerald-400"
      >
        <CircleQuestionMark className="h-4 w-4" />
        What are skills and tools?
      </button>
      <div
        id={id}
        hidden={!open}
        className="mt-2 space-y-2 rounded-md border border-slate-200 bg-slate-50 p-3 text-slate-600 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-300"
      >
        <p>
          <strong>A skill is knowledge; a tool is something Tonina can actually run.</strong>{" "}
          A skill is like a recipe, and a tool is like the oven.
        </p>
        <p className="font-medium">Example: “Check the quality of my reads”</p>
        <ol className="list-decimal space-y-0.5 pl-5">
          <li>
            The assistant reads the FastQC skill to learn how to do it and how to
            interpret the result.
          </li>
          <li>It proposes a plan that uses the FastQC tool.</li>
          <li>You approve it, the tool runs, and you get the report.</li>
        </ol>
        <p className="font-medium">They don't always come in pairs</p>
        <ul className="list-disc space-y-0.5 pl-5">
          <li>
            Several skills, one tool: the six Seurat skills (load, normalize, cluster
            and so on) all use the Seurat tool.
          </li>
          <li>
            A skill without a tool: the assistant can explain GATK, but cannot run it
            here.
          </li>
        </ul>
      </div>
    </div>
  );
}
