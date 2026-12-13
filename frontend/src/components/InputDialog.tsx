import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Button } from "./ui/Button";
import { Input } from "./ui/Input";
import { Modal } from "./ui/Modal";
import { Spinner } from "./ui/Spinner";

interface InputDialogProps {
  open: boolean;
  title: string;
  label: string;
  initialValue?: string;
  confirmLabel?: string;
  busy?: boolean;
  error?: string | null;
  onCancel: () => void;
  onSubmit: (value: string) => void;
}

export function InputDialog({
  open,
  title,
  label,
  initialValue = "",
  confirmLabel = "Save",
  busy = false,
  error = null,
  onCancel,
  onSubmit,
}: InputDialogProps) {
  const [value, setValue] = useState(initialValue);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setValue(initialValue);
      setLocalError(null);
    }
  }, [open, initialValue]);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = value.trim();
    if (!trimmed) {
      setLocalError("A value is required.");
      return;
    }
    onSubmit(trimmed);
  }

  return (
    <Modal
      open={open}
      title={title}
      onClose={onCancel}
      footer={
        <>
          <Button variant="ghost" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
          <Button type="submit" form="input-dialog-form" disabled={busy}>
            {busy ? <Spinner /> : null}
            {confirmLabel}
          </Button>
        </>
      }
    >
      <form id="input-dialog-form" onSubmit={handleSubmit} className="space-y-3">
        <label className="block space-y-1.5">
          <span className="text-xs font-medium text-slate-600 dark:text-slate-300">{label}</span>
          <Input value={value} onChange={(event) => setValue(event.target.value)} autoFocus />
        </label>
        {localError || error ? (
          <p role="alert" className="text-xs text-red-600 dark:text-red-400">
            {localError ?? error}
          </p>
        ) : null}
      </form>
    </Modal>
  );
}
