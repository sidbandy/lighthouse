import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { FactType } from "../api/types";
import { CORPUS_CHANGED } from "../lib/events";
import { useDialog } from "../lib/useDialog";

// Log a win in ten seconds, from anywhere.
//
// The corpus page is the right place to curate a history and the wrong place to
// capture one: nobody opens it the afternoon they ship a feature or fix the bug
// that took a week. By February the detail is gone, and the detail is what makes
// a résumé line or an interview answer checkable. So capture sits in the header,
// takes a title and a sentence, and writes a real corpus fact -- the same kind
// match scoring, tailoring, drafts and drift checking already read.
//
// It records only what the operator types. Nothing is expanded or rephrased.

const TYPES: { value: FactType; label: string }[] = [
  { value: "achievement", label: "Something I did" },
  { value: "project", label: "A project" },
  { value: "experience", label: "A role or internship" },
  { value: "skill", label: "A skill" },
];

export function QuickWinButton({ className = "" }: { className?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)} className={className}>
        + Log a win
      </button>
      {open && <QuickWinDialog onClose={() => setOpen(false)} />}
    </>
  );
}

function QuickWinDialog({ onClose }: { onClose: () => void }) {
  const { titleId, dialogProps } = useDialog(onClose);
  const [factType, setFactType] = useState<FactType>("achievement");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return;
    setSaving(true);
    setError(null);
    try {
      await api.createFact({ fact_type: factType, title: title.trim(), body: body.trim() });
      window.dispatchEvent(new Event(CORPUS_CHANGED));
      setSaved(title.trim());
      setTitle("");
      setBody("");
    } catch (err) {
      setError(String((err as Error).message ?? err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center p-4 sm:p-8 overflow-y-auto">
      <div className="fixed inset-0 bg-navy-900/40 backdrop-blur-sm animate-fade-in" onClick={onClose} />
      <div
        {...dialogProps}
        className="relative w-full max-w-lg bg-white rounded-xl border border-navy-200 shadow-lift animate-fade-in my-auto p-5 space-y-3 focus:outline-none text-navy-900"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id={titleId} className="text-base font-700">
              Log a win
            </h2>
            <p className="text-2xs text-navy-500 mt-0.5 leading-relaxed">
              While the detail is fresh. It becomes a fact in your corpus, used for match scores,
              tailoring and drafts.
            </p>
          </div>
          <button onClick={onClose} className="btn-ghost -mr-2 -mt-1 text-navy-500" aria-label="Close">
            ✕
          </button>
        </div>

        <form onSubmit={save} className="space-y-2.5">
          <label className="block text-2xs text-navy-500" htmlFor="lh-win-type">
            What it is
            <select
              id="lh-win-type"
              value={factType}
              onChange={(e) => setFactType(e.target.value as FactType)}
              className="field text-xs mt-1"
            >
              {TYPES.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.label}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-2xs text-navy-500" htmlFor="lh-win-title">
            In a line
            <input
              id="lh-win-title"
              required
              autoFocus
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Cut CI time from 22 to 9 minutes"
              className="field text-xs mt-1"
            />
          </label>
          <label className="block text-2xs text-navy-500" htmlFor="lh-win-body">
            The detail you will forget
            <textarea
              id="lh-win-body"
              value={body}
              onChange={(e) => setBody(e.target.value)}
              rows={3}
              placeholder="How, with what, and the number if there was one"
              className="field text-xs mt-1 resize-y"
            />
          </label>

          {error && (
            <p className="text-2xs text-bad" role="alert">
              {error}
            </p>
          )}
          <p role="status" className={saved ? "text-2xs text-good" : "sr-only"}>
            {saved ? (
              <>
                Saved “{saved}”.{" "}
                <Link to="/corpus" onClick={onClose} className="underline">
                  See your corpus
                </Link>
              </>
            ) : (
              ""
            )}
          </p>

          <div className="flex items-center gap-2">
            <button type="submit" disabled={saving || !title.trim()} className="btn-primary text-xs">
              {saving ? "Saving…" : saved ? "Save another" : "Save"}
            </button>
            <button type="button" onClick={onClose} className="btn-ghost text-xs">
              Done
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
