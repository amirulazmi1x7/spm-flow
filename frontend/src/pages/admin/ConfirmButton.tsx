// A button that asks "are you sure?" in place before an action that can't be undone
// (spec: docs/plans/admin-wordings-teachers.md). The parent's onConfirm handles every error itself,
// never throws, and resolves true when the action is done (the parent then re-renders the row and
// moves focus); on false the button goes back to idle with focus on it.
import { useEffect, useRef, useState } from "react";

export function ConfirmButton({
  label,
  question,
  confirmLabel,
  onConfirm,
  tone,
}: {
  label: string;
  question: string;
  confirmLabel: string;
  onConfirm: () => Promise<boolean>;
  tone: "primary" | "quiet";
}) {
  const [state, setState] = useState<"idle" | "asking" | "saving">("idle");
  const [refocus, setRefocus] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const confirm = useRef<HTMLButtonElement>(null);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    if (state === "asking") confirm.current?.focus();
  }, [state]);

  useEffect(() => {
    if (state === "idle" && refocus) {
      button.current?.focus();
      setRefocus(false);
    }
  }, [state, refocus]);

  async function go() {
    setState("saving");
    let ok = false;
    try {
      ok = await onConfirm();
    } finally {
      if (!ok && mounted.current) {
        setState("idle");
        setRefocus(true);
      }
    }
  }

  if (state === "idle") {
    return (
      <button ref={button} type="button" className={tone === "quiet" ? "btn sm quiet" : "btn sm"} onClick={() => setState("asking")}>
        {label}
      </button>
    );
  }

  const saving = state === "saving";
  return (
    <span className="confirm" role="group" aria-label={question}>
      <span className="small">{question}</span>
      <button ref={confirm} type="button" className={tone === "quiet" ? "btn sm warn" : "btn sm"} disabled={saving} onClick={go}>
        {saving ? "Saving…" : confirmLabel}
      </button>
      <button
        type="button"
        className="btn sm quiet"
        disabled={saving}
        onClick={() => {
          setState("idle");
          setRefocus(true);
        }}
      >
        Cancel
      </button>
    </span>
  );
}
