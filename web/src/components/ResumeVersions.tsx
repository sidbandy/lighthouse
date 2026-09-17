import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { ResumeVersion } from "../api/types";
import { RESUME_VERSIONS_CHANGED } from "../lib/events";

// Every saved résumé version: rename it, or delete it.
//
// A saved version used to appear nowhere until an application using it had been
// sent -- the board only listed versions with a sent application behind them.
// So a version saved by mistake, or under a name that stopped meaning anything,
// could be neither found nor removed.
//
// Deleting says what it will clear before it does. Applications keep their row
// and lose the reference, and knowing which résumé went where is the whole point
// of versions, so that is never a silent side effect.

export function ResumeVersions() {
  const [versions, setVersions] = useState<ResumeVersion[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api
      .resumeVersions()
      .then((v) => {
        setVersions(v);
        setError(null);
      })
      .catch((e) => setError(String((e as Error).message ?? e)));
  }, []);

  useEffect(() => {
    load();
    window.addEventListener(RESUME_VERSIONS_CHANGED, load);
    return () => window.removeEventListener(RESUME_VERSIONS_CHANGED, load);
  }, [load]);

  if (versions === null && !error) return null;

  return (
    <section className="card p-4 space-y-2.5">
      <h2 className="rule-label">Saved versions</h2>
      {error && (
        <p className="text-2xs text-bad" role="alert">
          {error}
        </p>
      )}
      {versions && versions.length === 0 ? (
        <p className="text-xs text-navy-500 leading-relaxed">
          None yet. Check a résumé above and save it as a version, then pick it on an application
          — the board can then say which version got responses.
        </p>
      ) : (
        <ul className="divide-y divide-navy-100">
          {versions?.map((v) => (
            <VersionRow key={v.id} version={v} onChanged={load} onError={setError} />
          ))}
        </ul>
      )}
    </section>
  );
}

function VersionRow({
  version,
  onChanged,
  onError,
}: {
  version: ResumeVersion;
  onChanged: () => void;
  onError: (message: string | null) => void;
}) {
  const [mode, setMode] = useState<"view" | "rename" | "confirm">("view");
  const [label, setLabel] = useState(version.label);
  const [busy, setBusy] = useState(false);

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    onError(null);
    try {
      await action();
      setMode("view");
      onChanged();
    } catch (e) {
      onError(String((e as Error).message ?? e));
    } finally {
      setBusy(false);
    }
  };

  const used = version.application_count;
  const saved = new Date(version.created_at).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });

  return (
    <li className="py-2 flex flex-wrap items-center gap-x-3 gap-y-1.5">
      {mode === "rename" ? (
        <form
          className="flex items-center gap-1.5 flex-1 min-w-[14rem]"
          onSubmit={(e) => {
            e.preventDefault();
            if (label.trim()) run(() => api.renameResumeVersion(version.id, label.trim()));
          }}
        >
          <input
            aria-label={`New name for ${version.label}`}
            autoFocus
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            className="field text-xs flex-1"
          />
          <button type="submit" disabled={busy || !label.trim()} className="btn-primary text-2xs">
            Save
          </button>
          <button
            type="button"
            onClick={() => {
              setLabel(version.label);
              setMode("view");
            }}
            className="btn-ghost text-2xs"
          >
            Cancel
          </button>
        </form>
      ) : (
        <div className="flex-1 min-w-[12rem]">
          <span className="text-xs font-600 text-navy-800">{version.label}</span>
          <span className="text-2xs text-navy-400 ml-2">
            saved {saved} · {used === 0 ? "not used on any application" : `used on ${used}`}
          </span>
        </div>
      )}

      {mode === "view" && (
        <div className="flex items-center gap-1">
          <button onClick={() => setMode("rename")} className="btn-ghost text-2xs">
            Rename
          </button>
          <button
            onClick={() => setMode("confirm")}
            className="btn-ghost text-2xs text-navy-400 hover:text-bad"
          >
            Delete
          </button>
        </div>
      )}

      {mode === "confirm" && (
        <div className="flex items-center gap-1.5 basis-full" role="alert">
          <span className="text-2xs text-navy-600">
            {used === 0
              ? "Delete this version?"
              : `Delete it? ${used} application${used === 1 ? "" : "s"} will no longer record which résumé ${used === 1 ? "was" : "were"} sent.`}
          </span>
          <button
            onClick={() => run(() => api.deleteResumeVersion(version.id))}
            disabled={busy}
            className="btn-toggle text-2xs text-bad"
          >
            Delete
          </button>
          <button onClick={() => setMode("view")} className="btn-ghost text-2xs">
            Keep
          </button>
        </div>
      )}
    </li>
  );
}
