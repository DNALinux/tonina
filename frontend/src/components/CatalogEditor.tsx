import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { CatalogDraft } from "../lib/types";
import { SkillsToolsHelp } from "./SkillsToolsHelp";
import { Button } from "./ui/Button";
import { Input } from "./ui/Input";
import { Modal } from "./ui/Modal";
import { Spinner } from "./ui/Spinner";

/** Starting values. A new catalog, or a copy of another one, has no key yet. */
export type EditorInitial = CatalogDraft & { key?: string; copyOf?: string };

interface CatalogEditorProps {
  initial: EditorInitial;
  onClose: () => void;
  onSaved: () => void;
}

const checkboxClass = "mt-0.5 h-4 w-4 shrink-0 rounded border-slate-300 text-emerald-600";

function toggled(list: string[], value: string): string[] {
  return list.includes(value) ? list.filter((item) => item !== value) : [...list, value];
}

export function CatalogEditor({ initial, onClose, onSaved }: CatalogEditorProps) {
  const [name, setName] = useState(initial.name);
  const [description, setDescription] = useState(initial.description);
  const [skills, setSkills] = useState(initial.skills);
  const [tools, setTools] = useState(initial.tools);
  const [filter, setFilter] = useState("");
  const items = useQuery({ queryKey: ["catalog-items"], queryFn: api.catalogItems });

  const save = useMutation({
    mutationFn: () =>
      api.saveCatalog({ name: name.trim(), description, skills, tools }, initial.key),
    onSuccess: onSaved,
  });

  const matches = (...texts: string[]) =>
    texts.join(" ").toLowerCase().includes(filter.trim().toLowerCase());

  const toggleSkill = (skill: string, related: string[]) => {
    // Turning a skill on also turns on the tools that run it.
    if (!skills.includes(skill)) {
      setTools([...tools, ...related.filter((slug) => !tools.includes(slug))]);
    }
    setSkills(toggled(skills, skill));
  };

  const canSave = name.trim() !== "" && skills.length + tools.length > 0;

  return (
    <Modal
      open
      wide
      title={
        initial.key
          ? "Edit catalog"
          : initial.copyOf
            ? `New catalog from “${initial.copyOf}”`
            : "New catalog"
      }
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={save.isPending}>
            Cancel
          </Button>
          <Button onClick={() => save.mutate()} disabled={!canSave || save.isPending}>
            {save.isPending ? <Spinner /> : null}
            {initial.key ? "Save changes" : "Create catalog"}
          </Button>
        </>
      }
    >
      <div className="max-h-[calc(100vh-11rem)] space-y-3 overflow-y-auto px-0.5">
        {initial.copyOf ? (
          <p className="text-xs text-slate-500 dark:text-slate-400">
            This makes your own copy, already filled in. Rename it and tick or untick
            what you want. “{initial.copyOf}” stays as it is.
          </p>
        ) : null}
        <div className="grid gap-3 md:grid-cols-2">
          <label className="space-y-1.5">
            <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
              Name
            </span>
            <Input
              value={name}
              maxLength={80}
              onChange={(event) => setName(event.target.value)}
            />
          </label>
          <label className="space-y-1.5">
            <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
              Description (optional)
            </span>
            <Input
              value={description}
              maxLength={300}
              onChange={(event) => setDescription(event.target.value)}
            />
          </label>
        </div>
        <SkillsToolsHelp />
        <Input
          aria-label="Filter skills and tools"
          placeholder="Filter skills and tools"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
        />
        {items.isPending ? (
          <div className="flex h-32 items-center justify-center">
            <Spinner />
          </div>
        ) : items.isError ? (
          <p role="alert" className="text-xs text-red-600 dark:text-red-400">
            {items.error.message}
          </p>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            <fieldset className="min-w-0">
              <legend className="mb-1 text-xs font-semibold">
                Skills ({skills.length})
                <span className="ml-1 font-normal text-slate-500 dark:text-slate-400">
                  what the assistant knows how to do
                </span>
              </legend>
              <div className="max-h-[45vh] space-y-1.5 overflow-y-auto pr-1">
                {items.data.skills
                  .filter((skill) => matches(skill.name, skill.description))
                  .map((skill) => (
                    <label key={skill.name} className="flex items-start gap-2 text-xs">
                      <input
                        type="checkbox"
                        aria-label={`Skill ${skill.name}`}
                        className={checkboxClass}
                        checked={skills.includes(skill.name)}
                        onChange={() => toggleSkill(skill.name, skill.tools)}
                      />
                      <span className="min-w-0">
                        <span className="font-medium">{skill.name}</span>
                        <span className="line-clamp-2 text-[11px] text-slate-500 dark:text-slate-400">
                          {skill.description}
                        </span>
                      </span>
                    </label>
                  ))}
              </div>
            </fieldset>
            <fieldset className="min-w-0">
              <legend className="mb-1 text-xs font-semibold">
                Tools ({tools.length})
                <span className="ml-1 font-normal text-slate-500 dark:text-slate-400">
                  what it can run here
                </span>
              </legend>
              <div className="max-h-[45vh] space-y-1.5 overflow-y-auto pr-1">
                {items.data.tools
                  .filter((tool) => matches(tool.slug, tool.name, tool.description))
                  .map((tool) => (
                    <label key={tool.slug} className="flex items-start gap-2 text-xs">
                      <input
                        type="checkbox"
                        aria-label={`Tool ${tool.name}`}
                        className={checkboxClass}
                        checked={tools.includes(tool.slug)}
                        onChange={() => setTools(toggled(tools, tool.slug))}
                      />
                      <span className="min-w-0">
                        <span className="font-medium">{tool.name}</span>
                        <span className="line-clamp-2 text-[11px] text-slate-500 dark:text-slate-400">
                          {tool.description}
                        </span>
                      </span>
                    </label>
                  ))}
              </div>
            </fieldset>
          </div>
        )}
        {save.isError ? (
          <p role="alert" className="text-xs text-red-600 dark:text-red-400">
            {save.error.message}
          </p>
        ) : null}
      </div>
    </Modal>
  );
}
