import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { TargetCompany, Tmay } from "../api/types";

// "Tell me about yourself" — written in advance, said out loud, timed.
//
// It opens nearly every interview and is the one answer that can be prepared
// word for word, which is why arriving without one is so costly. Every line
// here traces to a corpus fact, and the company beat quotes a real opening on
// their own board or is left out entirely.
//
// The drill is the point. Reading it once is not preparation; saying it while a
// clock runs is, which is why this hands off to the recorder rather than
// stopping at a script.

export function TmayPanel({ onDrill }: { onDrill: (script: string) => void }) {
  const [tmay, setTmay] = useState<Tmay | null>(null);
  const [targets, setTargets] = useState<TargetCompany[]>([]);
  const [companyId, setCompanyId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback((id: string) => {
    setLoading(true);
    api
      .tmay(id || undefined)
      .then((t) => {
        setTmay(t);
        setError(null);
      })
      .catch((e) => {
        setTmay(null);
        setError(String((e as Error).message ?? e));
      })
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    load(companyId);
  }, [companyId, load]);

  useEffect(() => {
    api
      .onboarding()
      .then((o) => setTargets(o.targets))
      .catch(() => setTargets([]));
  }, []);

  return (
    <section className="card p-4 space-y-2.5">
      <div className="flex items-baseline justify-between gap-3 flex-wrap">
        <div>
          <h2 className="rule-label">Tell me about yourself</h2>
          <p className="text-2xs text-navy-500 mt-0.5 leading-relaxed">
            Ninety seconds that open almost every interview. Built from your corpus — every
            line traces to something you logged.
          </p>
        </div>
        {targets.length > 0 && (
          <label className="text-2xs text-navy-500">
            <span className="sr-only">Tailor to a target company</span>
            <select
              value={companyId}
              onChange={(e) => setCompanyId(e.target.value)}
              className="field text-2xs py-1"
            >
              <option value="">No company</option>
              {targets.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {error && (
        <p className="text-xs text-navy-500 leading-relaxed" role="alert">
          {error}
        </p>
      )}
      {loading && !tmay && <p className="text-2xs text-navy-400">Building it…</p>}

      {tmay && (
        <>
          <p className="text-sm text-navy-800 leading-relaxed whitespace-pre-wrap bg-paper rounded-lg border border-navy-200 p-3">
            {tmay.script}
          </p>
          <div className="flex items-center gap-2 flex-wrap">
            <button onClick={() => onDrill(tmay.script)} className="btn-primary text-xs">
              Practise it out loud
            </button>
            <button
              onClick={() => navigator.clipboard?.writeText(tmay.script)}
              className="btn-toggle text-xs"
            >
              Copy
            </button>
            <span className="text-2xs text-navy-400">{tmay.timing_note}</span>
          </div>
          {tmay.company_name && !tmay.company_hook && (
            <p className="text-2xs text-navy-400 leading-relaxed">
              No live posting from {tmay.company_name} to point at, so the script does not
              claim a reason for wanting them. Refresh postings, or say it in your own words.
            </p>
          )}
          {tmay.warnings.map((w) => (
            <p key={w} className="text-2xs text-warn leading-relaxed">
              {w}
            </p>
          ))}
          <p className="text-2xs text-navy-400">
            Built from {tmay.source_fact_ids.length} corpus fact
            {tmay.source_fact_ids.length === 1 ? "" : "s"}
            {tmay.provider === "rule_based" && " · template"}. {tmay.grounding_note}
          </p>
        </>
      )}
    </section>
  );
}
