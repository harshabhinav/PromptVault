import React, { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient, useMutation } from "@tanstack/react-query";
import { motion, AnimatePresence } from "framer-motion";
import {
  Sparkles, Trophy, AlertCircle, CheckCircle2, Loader2, Plus, Trash2,
  History, Scale, Beaker, BarChart3, Lightbulb, KeyRound, X, FileText,
  LayoutGrid,
} from "lucide-react";
import {
  blueprintApi,
  versionApi,
  evaluationApi,
  Blueprint,
  Version,
  EvaluationResponse,
  EvaluationPromptReport,
  EvaluationSummary,
} from "../services/api";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { Label } from "../components/ui/Label";

type Mode = "static" | "performance";

const confidenceColor = (c: string | null | undefined) =>
  c === "high" ? "text-emerald-400" : c === "medium" ? "text-amber-400" : "text-muted-foreground";

const winnerLabel = (w: string | null | undefined) =>
  w === "tie" ? "Tie" : w === "A" ? "Prompt A wins" : w === "B" ? "Prompt B wins" : "—";

const scoreTone = (a: number | null | undefined, b: number | null | undefined, side: "A" | "B") => {
  if (a == null || b == null) return "text-foreground";
  if (a === b) return "text-foreground";
  const winning = (side === "A") === (a > b);
  return winning ? "text-emerald-400" : "text-rose-300";
};

export const Evaluate: React.FC = () => {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  // Deep-link hydration: the Git Diff page hands off a comparison via
  //   /ai-evaluation?blueprintA=<id>&versionA=<id>&blueprintB=<id>&versionB=<id>&auto=1
  // Parse once per mount. `auto=1` means fire the evaluation as soon as
  // both prompt previews resolve; the flag is stripped from the URL
  // before the request goes out so refreshing the results page never
  // re-runs the evaluation.
  const urlHydration = useMemo(() => {
    const read = (key: string) => {
      const v = parseInt(searchParams.get(key) || "", 10);
      return Number.isFinite(v) ? v : null;
    };
    return {
      blueprintA: read("blueprintA"),
      versionA: read("versionA"),
      blueprintB: read("blueprintB"),
      versionB: read("versionB"),
      auto: searchParams.get("auto") === "1",
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const { data: blueprints = [], isLoading: blueprintsLoading } = useQuery<Blueprint[]>({
    queryKey: ["blueprints"],
    queryFn: blueprintApi.list,
  });
  const { data: providerStatus } = useQuery({
    queryKey: ["evaluation-provider"],
    queryFn: evaluationApi.providerStatus,
    retry: false,
  });
  const { data: defaults } = useQuery({
    queryKey: ["evaluation-defaults"],
    queryFn: evaluationApi.defaults,
  });
  const { data: history = [] } = useQuery<EvaluationSummary[]>({
    queryKey: ["evaluations"],
    queryFn: evaluationApi.list,
  });

  const [mode, setMode] = useState<Mode>("static");
  const [blueprintAId, setBlueprintAId] = useState<number | "">(urlHydration.blueprintA ?? "");
  const [blueprintBId, setBlueprintBId] = useState<number | "">(urlHydration.blueprintB ?? "");
  const [versionAId, setVersionAId] = useState<number | "">(urlHydration.versionA ?? "");
  const [versionBId, setVersionBId] = useState<number | "">(urlHydration.versionB ?? "");
  const [testInputs, setTestInputs] = useState<string[]>([""]);
  const [selectedParams, setSelectedParams] = useState<Set<string>>(new Set());
  const [latest, setLatest] = useState<EvaluationResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const resultsRef = useRef<HTMLDivElement | null>(null);
  // Guards the auto-run path. Flipped to true the moment we either
  // dispatch the evaluation or decide we can't (missing version,
  // same-version pair, no params). Nothing re-fires in the same
  // mount, no matter how many re-renders happen.
  const autoRunFiredRef = useRef<boolean>(false);

  // After a fresh evaluation lands (runMutation sets `latest`), scroll the
  // results panel into view. Keyed on `latest.id` so that opening an older
  // evaluation from the History list also scrolls to the panel.
  useEffect(() => {
    if (!latest) return;
    const node = resultsRef.current;
    if (!node) return;
    const id = window.setTimeout(() => {
      node.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 80);
    return () => window.clearTimeout(id);
  }, [latest?.id]);

  useEffect(() => {
    if (defaults?.parameters?.length && selectedParams.size === 0) {
      setSelectedParams(new Set(defaults.parameters));
    }
  }, [defaults, selectedParams.size]);

  const { data: versionsA = [], isLoading: versionsALoading } = useQuery<Version[]>({
    queryKey: ["versions", blueprintAId],
    queryFn: () => versionApi.list(Number(blueprintAId)),
    enabled: typeof blueprintAId === "number",
  });
  const { data: versionsB = [], isLoading: versionsBLoading } = useQuery<Version[]>({
    queryKey: ["versions", blueprintBId],
    queryFn: () => versionApi.list(Number(blueprintBId)),
    enabled: typeof blueprintBId === "number",
  });

  // Live prompt previews. versionApi.list already returns the full
  // system/user prompt for each version (straight from PostgreSQL), so
  // derive the preview from the cached list rather than firing a second
  // GET per selection change.
  const selectedVersionA = useMemo(
    () => versionsA.find((v) => v.id === versionAId),
    [versionsA, versionAId]
  );
  const selectedVersionB = useMemo(
    () => versionsB.find((v) => v.id === versionBId),
    [versionsB, versionBId]
  );
  const selectedBlueprintA = useMemo(
    () => blueprints.find((bp) => bp.id === blueprintAId),
    [blueprints, blueprintAId]
  );
  const selectedBlueprintB = useMemo(
    () => blueprints.find((bp) => bp.id === blueprintBId),
    [blueprints, blueprintBId]
  );

  // Both previews are considered "loaded" once their respective
  // version row has resolved. Same-version-vs-itself and blueprint
  // selection are also handled here so the Evaluate button only
  // enables when a real, consistent pair is on screen.
  const bothVersionsLoaded = Boolean(selectedVersionA && selectedVersionB);
  const sameVersionSelected =
    !!versionAId && !!versionBId && versionAId === versionBId;
  const canEvaluate = bothVersionsLoaded && !sameVersionSelected;

  // Auto-run flow handed off from the Git Diff page. Fires exactly
  // once per mount, once every precondition is true:
  //   - ?auto=1 was on the URL at mount
  //   - the provider is configured
  //   - both blueprint rows are the user's (list already scoped to them)
  //   - both version lists have finished loading
  //   - both selected versions actually exist in those lists (ownership)
  //   - the two versions are distinct
  //   - the default parameter set has seeded
  // On any failed precondition that can't recover (missing/unowned
  // version, same-version pair), we set an error and flip the ref so
  // nothing retries. On success, we strip `auto` from the URL first
  // so a refresh on the results view never re-runs the evaluation.
  useEffect(() => {
    if (!urlHydration.auto) return;
    if (autoRunFiredRef.current) return;
    if (!providerStatus?.configured) return;

    const bpA = blueprints.find((bp) => bp.id === urlHydration.blueprintA);
    const bpB = blueprints.find((bp) => bp.id === urlHydration.blueprintB);
    if (!bpA || !bpB) {
      // Blueprints list still loading, or one of them isn't owned by
      // this user. Wait for the list; if it's loaded and still missing,
      // surface an error and stop.
      if (blueprints.length > 0) {
        autoRunFiredRef.current = true;
        setErrorMessage(
          "One of the selected blueprints is unavailable. Pick a pair manually."
        );
      }
      return;
    }

    if (versionsALoading || versionsBLoading) return;

    if (!selectedVersionA || !selectedVersionB) {
      autoRunFiredRef.current = true;
      setErrorMessage(
        "Could not load one of the selected prompt versions. Pick them manually."
      );
      return;
    }

    if (sameVersionSelected) {
      autoRunFiredRef.current = true;
      setErrorMessage("Prompt A and Prompt B must be different versions.");
      return;
    }

    if (selectedParams.size === 0) return;

    autoRunFiredRef.current = true;
    const next = new URLSearchParams(searchParams);
    next.delete("auto");
    setSearchParams(next, { replace: true });
    runMutation.mutate();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    urlHydration.auto,
    providerStatus?.configured,
    blueprints,
    versionsALoading,
    versionsBLoading,
    selectedVersionA,
    selectedVersionB,
    sameVersionSelected,
    selectedParams.size,
  ]);

  const toggleParam = (p: string) => {
    setSelectedParams((prev) => {
      const next = new Set(prev);
      if (next.has(p)) next.delete(p);
      else next.add(p);
      return next;
    });
  };

  const addTestInput = () => setTestInputs((prev) => (prev.length >= 5 ? prev : [...prev, ""]));
  const removeTestInput = (idx: number) =>
    setTestInputs((prev) => (prev.length <= 1 ? prev : prev.filter((_, i) => i !== idx)));
  const updateTestInput = (idx: number, v: string) =>
    setTestInputs((prev) => prev.map((x, i) => (i === idx ? v : x)));

  const runMutation = useMutation({
    mutationFn: async () => {
      setErrorMessage(null);
      if (!versionAId || !versionBId) throw new Error("Pick both Prompt A and Prompt B versions.");
      if (versionAId === versionBId) throw new Error("Prompt A and Prompt B must be different versions.");
      const parameters = Array.from(selectedParams);
      if (!parameters.length) throw new Error("Pick at least one evaluation parameter.");
      if (mode === "static") {
        return evaluationApi.runStatic({
          version_a_id: Number(versionAId),
          version_b_id: Number(versionBId),
          parameters,
        });
      }
      const cleaned = testInputs.map((t) => t.trim()).filter(Boolean);
      if (!cleaned.length) throw new Error("Add at least one test input for performance mode.");
      return evaluationApi.runPerformance({
        version_a_id: Number(versionAId),
        version_b_id: Number(versionBId),
        test_inputs: cleaned,
        parameters,
      });
    },
    onSuccess: (data) => {
      setLatest(data);
      qc.invalidateQueries({ queryKey: ["evaluations"] });
      // Dashboard metrics (Comparison Runs + Avg AI Score) are derived
      // from completed evaluations; refresh them so the new run shows up
      // immediately.
      qc.invalidateQueries({ queryKey: ["dashboard-stats"] });
      qc.invalidateQueries({ queryKey: ["blueprints"] });
    },
    onError: (err: any) => {
      const detail =
        err?.response?.data?.detail || err?.message || "Evaluation failed. Try again.";
      setErrorMessage(typeof detail === "string" ? detail : JSON.stringify(detail));
    },
  });

  const openHistory = useMutation({
    mutationFn: (id: number) => evaluationApi.get(id),
    onSuccess: (data) => setLatest(data),
  });

  const deleteHistory = useMutation({
    mutationFn: (id: number) => evaluationApi.delete(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["evaluations"] });
      qc.invalidateQueries({ queryKey: ["dashboard-stats"] });
      qc.invalidateQueries({ queryKey: ["blueprints"] });
      setLatest((prev) => prev && prev.id ? prev : prev);
    },
  });

  const [showClearAll, setShowClearAll] = useState(false);
  const [clearAllError, setClearAllError] = useState<string | null>(null);
  const clearAllHistory = useMutation({
    mutationFn: () => evaluationApi.deleteAll(),
    onMutate: () => setClearAllError(null),
    onSuccess: async () => {
      setLatest(null);
      await qc.invalidateQueries({ queryKey: ["evaluations"] });
      await qc.refetchQueries({ queryKey: ["evaluations"] });
      await qc.invalidateQueries({ queryKey: ["dashboard-stats"] });
      await qc.invalidateQueries({ queryKey: ["blueprints"] });
      setShowClearAll(false);
    },
    onError: (err: any) => {
      const detail =
        err?.response?.data?.detail ||
        err?.message ||
        "Could not delete history. Try again.";
      setClearAllError(typeof detail === "string" ? detail : JSON.stringify(detail));
    },
  });

  const paramOptions = defaults?.parameters || [];

  const providerBanner = useMemo(() => {
    if (!providerStatus) return null;
    if (!providerStatus.configured) {
      return (
        <div className="p-4 rounded-xl border border-amber-500/40 bg-amber-500/10 text-amber-200 flex flex-col sm:flex-row sm:items-center gap-3 justify-between">
          <div className="flex items-start gap-2 text-xs">
            <KeyRound className="h-4 w-4 shrink-0 mt-0.5 text-amber-300" />
            <span className="leading-relaxed">
              Configure your AI API key in Settings to start evaluating prompts.
            </span>
          </div>
          <Button
            size="sm"
            onClick={() => navigate("/settings")}
            className="shrink-0 h-8 text-[11px] font-semibold bg-amber-500/80 hover:bg-amber-500 text-black gap-1.5"
          >
            <KeyRound className="h-3.5 w-3.5" /> Go to Settings
          </Button>
        </div>
      );
    }
    return (
      <div className="p-3 rounded-xl border border-indigo-500/30 bg-indigo-500/5 text-indigo-200 text-xs flex items-center gap-2">
        <Sparkles className="h-3.5 w-3.5 text-indigo-400 shrink-0" />
        Judge: <span className="font-mono">{providerStatus.judge_model}</span> · provider:{" "}
        <span className="font-mono">{providerStatus.providers.join(", ") || "gemini"}</span>
      </div>
    );
  }, [providerStatus, navigate]);

  return (
    <div className="space-y-6 font-sans max-w-7xl mx-auto">
      {/* Header */}
      <div className="flex flex-col gap-2">
        <h1 className="text-2xl font-black text-foreground flex items-center gap-2">
          <Scale className="h-5 w-5 text-indigo-400" />
          AI Evaluation
        </h1>
        <p className="text-xs text-muted-foreground max-w-3xl">
          Compare any two prompt versions on ten rubric parameters, or run them against your own
          test inputs and let the AI judge the outputs. Your Gemini API key is pulled automatically
          from Settings — no need to paste it here.
        </p>
      </div>

      {providerBanner}

      {/* Setup card */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-6">
          {!blueprintsLoading && blueprints.length === 0 ? (
            <NoBlueprintsEmptyState onCreate={() => navigate("/dashboard")} />
          ) : (
          <div className="rounded-2xl border border-border/70 bg-card/60 backdrop-blur-xl p-5 space-y-5">
            {/* Mode switcher */}
            <div className="flex items-center justify-between gap-3">
              <div className="text-xs font-bold uppercase tracking-wider text-muted-foreground">Mode</div>
              <div className="inline-flex rounded-xl border border-border/60 p-0.5 bg-secondary/30 text-xs">
                <button
                  onClick={() => setMode("static")}
                  className={`px-3 py-1.5 rounded-lg font-semibold transition-all flex items-center gap-1.5 ${
                    mode === "static" ? "bg-indigo-500/20 text-indigo-300 border border-indigo-500/40" : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  <BarChart3 className="h-3.5 w-3.5" />
                  Static
                </button>
                <button
                  onClick={() => setMode("performance")}
                  className={`ml-0.5 px-3 py-1.5 rounded-lg font-semibold transition-all flex items-center gap-1.5 ${
                    mode === "performance" ? "bg-indigo-500/20 text-indigo-300 border border-indigo-500/40" : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  <Beaker className="h-3.5 w-3.5" />
                  Performance
                </button>
              </div>
            </div>

            {/* Prompt A / Prompt B selectors */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <PromptSlot
                title="Prompt A"
                accent="indigo"
                blueprints={blueprints}
                blueprintId={blueprintAId}
                versionId={versionAId}
                versions={versionsA}
                onBlueprintChange={(id) => {
                  setBlueprintAId(id);
                  setVersionAId("");
                }}
                onVersionChange={setVersionAId}
              />
              <PromptSlot
                title="Prompt B"
                accent="purple"
                blueprints={blueprints}
                blueprintId={blueprintBId}
                versionId={versionBId}
                versions={versionsB}
                onBlueprintChange={(id) => {
                  setBlueprintBId(id);
                  setVersionBId("");
                }}
                onVersionChange={setVersionBId}
              />
            </div>

            {/* Live prompt previews */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <PromptPreview
                title="Prompt A"
                accent="indigo"
                blueprint={selectedBlueprintA}
                version={selectedVersionA}
                blueprintSelected={typeof blueprintAId === "number"}
                versionSelected={typeof versionAId === "number"}
                loading={typeof blueprintAId === "number" && versionsALoading}
              />
              <PromptPreview
                title="Prompt B"
                accent="purple"
                blueprint={selectedBlueprintB}
                version={selectedVersionB}
                blueprintSelected={typeof blueprintBId === "number"}
                versionSelected={typeof versionBId === "number"}
                loading={typeof blueprintBId === "number" && versionsBLoading}
              />
            </div>

            {sameVersionSelected && (
              <div className="p-3 rounded-xl border border-amber-500/40 bg-amber-500/10 text-amber-200 text-xs flex items-start gap-2">
                <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-amber-300" />
                <span>
                  Prompt A and Prompt B are the same version. Pick a different
                  version on one side to compare.
                </span>
              </div>
            )}

            {/* Parameter grid */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <div className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
                  Evaluation Parameters ({selectedParams.size}/{paramOptions.length})
                </div>
                <div className="flex gap-2 text-[10px]">
                  <button
                    onClick={() => setSelectedParams(new Set(paramOptions))}
                    className="text-indigo-400 hover:text-indigo-300"
                  >
                    All
                  </button>
                  <span className="text-muted-foreground/60">·</span>
                  <button
                    onClick={() => setSelectedParams(new Set())}
                    className="text-rose-400 hover:text-rose-300"
                  >
                    None
                  </button>
                </div>
              </div>
              <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
                {paramOptions.map((p) => {
                  const on = selectedParams.has(p);
                  return (
                    <button
                      key={p}
                      onClick={() => toggleParam(p)}
                      className={`text-left px-3 py-2 rounded-xl border text-xs font-medium transition-all ${
                        on
                          ? "bg-indigo-500/10 border-indigo-500/40 text-indigo-200"
                          : "bg-card/40 border-border/60 text-muted-foreground hover:text-foreground hover:bg-secondary/40"
                      }`}
                    >
                      {p}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Performance test inputs */}
            {mode === "performance" && (
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <div className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
                    Test Inputs ({testInputs.length}/5)
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={addTestInput}
                    disabled={testInputs.length >= 5}
                    className="h-7 text-[10px]"
                  >
                    <Plus className="h-3 w-3 mr-1" /> Add
                  </Button>
                </div>
                <div className="space-y-2">
                  {testInputs.map((val, idx) => (
                    <div key={idx} className="flex items-start gap-2">
                      <textarea
                        value={val}
                        onChange={(e) => updateTestInput(idx, e.target.value)}
                        placeholder={`Test input #${idx + 1}`}
                        rows={2}
                        className="flex-1 bg-card/40 border border-border/60 rounded-xl px-3 py-2 text-xs font-mono focus:outline-none focus:border-indigo-500/60 resize-y"
                      />
                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => removeTestInput(idx)}
                        disabled={testInputs.length <= 1}
                        className="h-8 w-8 shrink-0 text-rose-400 hover:text-rose-300"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Error */}
            {errorMessage && (
              <div className="p-3 rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-300 text-xs flex items-start gap-2">
                <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                <span>{errorMessage}</span>
              </div>
            )}

            {/* Evaluate button. Disabled until both previews are visible
                 — guarantees the evaluation runs against exactly the prompt
                 content shown on screen. */}
            <Button
              onClick={() => runMutation.mutate()}
              disabled={
                runMutation.isPending ||
                !providerStatus?.configured ||
                !canEvaluate
              }
              title={
                !canEvaluate
                  ? sameVersionSelected
                    ? "Pick two different versions"
                    : "Select a blueprint and version for both Prompt A and Prompt B"
                  : undefined
              }
              className="w-full h-10 text-xs font-bold bg-gradient-to-r from-indigo-600 via-indigo-500 to-purple-600 hover:brightness-110 text-white shadow-lg shadow-indigo-500/25 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {runMutation.isPending ? (
                <span className="flex items-center gap-2">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  {mode === "performance" ? "Generating & judging…" : "Judging prompts…"}
                </span>
              ) : (
                <span className="flex items-center gap-2">
                  <Sparkles className="h-4 w-4" />
                  Evaluate Prompts
                </span>
              )}
            </Button>
          </div>
          )}

          {/* Results */}
          <div ref={resultsRef} className="scroll-mt-6">
            <AnimatePresence mode="wait">
              {latest && <ResultsPanel key={latest.id} data={latest} />}
            </AnimatePresence>
          </div>
        </div>

        {/* History */}
        <div className="rounded-2xl border border-border/70 bg-card/60 backdrop-blur-xl p-4 space-y-3 h-fit lg:sticky lg:top-6">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-muted-foreground">
              <History className="h-3.5 w-3.5" /> History
              {history.length > 0 && (
                <span className="text-[10px] font-mono text-muted-foreground/70 normal-case tracking-normal">
                  ({history.length})
                </span>
              )}
            </div>
            {history.length > 0 && (
              <button
                onClick={() => { setClearAllError(null); setShowClearAll(true); }}
                title="Delete all evaluations"
                className="flex items-center gap-1 text-[10px] font-semibold text-rose-400 hover:text-rose-300 border border-rose-500/30 hover:border-rose-500/50 bg-rose-500/5 hover:bg-rose-500/10 rounded-lg px-2 py-1 transition-colors"
              >
                <Trash2 className="h-3 w-3" />
                Clear all
              </button>
            )}
          </div>
          {history.length === 0 ? (
            <div className="text-[11px] text-muted-foreground py-4 text-center">
              No past evaluations yet.
            </div>
          ) : (
            <ul className="space-y-1.5 max-h-[520px] overflow-y-auto pr-1">
              {history.map((h) => (
                <li
                  key={h.id}
                  className={`group rounded-xl border px-3 py-2 text-xs transition-all cursor-pointer ${
                    latest?.id === h.id
                      ? "border-indigo-500/60 bg-indigo-500/10"
                      : "border-border/60 bg-card/40 hover:bg-secondary/40"
                  }`}
                  onClick={() => openHistory.mutate(h.id)}
                >
                  <div className="flex items-center justify-between">
                    <div className="font-semibold text-foreground flex items-center gap-1.5">
                      {h.mode === "static" ? (
                        <BarChart3 className="h-3 w-3 text-indigo-400" />
                      ) : (
                        <Beaker className="h-3 w-3 text-purple-400" />
                      )}
                      #{h.id} · {h.mode}
                    </div>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        if (window.confirm("Delete this evaluation?")) {
                          deleteHistory.mutate(h.id);
                          if (latest?.id === h.id) setLatest(null);
                        }
                      }}
                      className="opacity-0 group-hover:opacity-100 text-rose-400 hover:text-rose-300"
                      title="Delete"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </div>
                  <div className="mt-1 flex items-center justify-between text-[10px] text-muted-foreground">
                    <span>{new Date(h.created_at).toLocaleString()}</span>
                    <span className={h.status === "failed" ? "text-rose-400" : ""}>{h.status}</span>
                  </div>
                  {h.status === "completed" && (
                    <div className="mt-1 flex items-center justify-between text-[10px]">
                      <span>
                        A: <strong>{h.score_a?.toFixed(1)}</strong> · B:{" "}
                        <strong>{h.score_b?.toFixed(1)}</strong>
                      </span>
                      <span className="text-indigo-300">{winnerLabel(h.winner)}</span>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {/* Clear-all confirmation */}
      <AnimatePresence>
        {showClearAll && (
          <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-center justify-center z-[60] p-4">
            <div
              className="absolute inset-0"
              onClick={() => !clearAllHistory.isPending && setShowClearAll(false)}
            />
            <motion.div
              initial={{ scale: 0.95, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              exit={{ scale: 0.95, opacity: 0 }}
              transition={{ duration: 0.15, ease: "easeOut" }}
              className="relative bg-card border border-border rounded-xl w-full max-w-sm p-6 shadow-2xl z-[61] flex flex-col font-sans select-none"
            >
              <div className="flex items-center justify-between border-b border-border/50 pb-3">
                <h3 className="font-bold text-sm tracking-tight text-foreground flex items-center gap-2">
                  <Trash2 className="h-4 w-4 text-rose-500" />
                  Delete all evaluations?
                </h3>
                <button
                  onClick={() => setShowClearAll(false)}
                  disabled={clearAllHistory.isPending}
                  className="text-muted-foreground hover:text-foreground disabled:opacity-50 transition-colors"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="py-4 text-xs text-muted-foreground leading-relaxed">
                This permanently removes every evaluation on your account
                {history.length > 0 && <> ({history.length} total)</>} and every
                parameter score they produced. Prompt versions and blueprints are
                not affected. This cannot be undone.
              </div>
              {clearAllError && (
                <div className="mb-3 p-2.5 rounded-lg border border-rose-500/40 bg-rose-500/10 text-rose-300 text-[11px] flex items-start gap-2">
                  <AlertCircle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                  <span>{clearAllError}</span>
                </div>
              )}
              <div className="flex items-center justify-end gap-2 pt-3 border-t border-border/50">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setShowClearAll(false)}
                  disabled={clearAllHistory.isPending}
                  className="h-8 text-xs px-3 font-semibold"
                >
                  Cancel
                </Button>
                <Button
                  size="sm"
                  onClick={() => clearAllHistory.mutate()}
                  disabled={clearAllHistory.isPending}
                  className="h-8 text-xs px-4 bg-rose-600 hover:bg-rose-700 text-white font-semibold shadow-md"
                >
                  {clearAllHistory.isPending ? (
                    <span className="flex items-center gap-1.5">
                      <Loader2 className="h-3 w-3 animate-spin" /> Deleting…
                    </span>
                  ) : (
                    <>Delete all</>
                  )}
                </Button>
              </div>
            </motion.div>
          </div>
        )}
      </AnimatePresence>
    </div>
  );
};

// ---------- subcomponents ----------

const NoBlueprintsEmptyState: React.FC<{ onCreate: () => void }> = ({ onCreate }) => (
  <div className="rounded-2xl border border-border/70 bg-card/60 backdrop-blur-xl p-10 flex flex-col items-center justify-center text-center gap-3">
    <div className="h-12 w-12 rounded-xl bg-indigo-500/15 border border-indigo-500/30 flex items-center justify-center text-indigo-300">
      <LayoutGrid className="h-5 w-5" />
    </div>
    <div className="space-y-1">
      <h3 className="text-sm font-bold text-foreground">No blueprints yet</h3>
      <p className="text-xs text-muted-foreground max-w-sm leading-relaxed">
        Create a prompt blueprint and save at least one version. Once
        you do, pick two versions here and AI Evaluation will judge
        them on the ten rubric parameters.
      </p>
    </div>
    <Button
      size="sm"
      onClick={onCreate}
      className="mt-1 h-8 text-xs font-semibold bg-gradient-to-r from-indigo-600 to-purple-600 hover:brightness-110 text-white shadow-md shadow-indigo-500/20 gap-1.5"
    >
      <Sparkles className="h-3.5 w-3.5" />
      Create your first blueprint
    </Button>
  </div>
);

const PromptSlot: React.FC<{
  title: string;
  accent: "indigo" | "purple";
  blueprints: Blueprint[];
  blueprintId: number | "";
  versionId: number | "";
  versions: Version[];
  onBlueprintChange: (id: number | "") => void;
  onVersionChange: (id: number | "") => void;
}> = ({ title, accent, blueprints, blueprintId, versionId, versions, onBlueprintChange, onVersionChange }) => {
  const border = accent === "indigo" ? "border-indigo-500/40" : "border-purple-500/40";
  const tag = accent === "indigo" ? "text-indigo-300" : "text-purple-300";
  return (
    <div className={`rounded-xl border bg-card/40 p-4 space-y-3 ${border}`}>
      <div className={`text-[10px] font-bold uppercase tracking-widest ${tag}`}>{title}</div>
      <div className="space-y-1.5">
        <Label className="text-[10px] text-muted-foreground">Blueprint</Label>
        <select
          value={blueprintId}
          onChange={(e) => onBlueprintChange(e.target.value ? Number(e.target.value) : "")}
          className="w-full bg-card/60 border border-border/60 rounded-lg px-2 py-1.5 text-xs focus:outline-none focus:border-indigo-500/60"
        >
          <option value="">— pick a blueprint —</option>
          {blueprints.map((bp) => (
            <option key={bp.id} value={bp.id}>{bp.name}</option>
          ))}
        </select>
      </div>
      <div className="space-y-1.5">
        <Label className="text-[10px] text-muted-foreground">Version</Label>
        <select
          value={versionId}
          onChange={(e) => onVersionChange(e.target.value ? Number(e.target.value) : "")}
          disabled={!versions.length}
          className="w-full bg-card/60 border border-border/60 rounded-lg px-2 py-1.5 text-xs disabled:opacity-50 focus:outline-none focus:border-indigo-500/60"
        >
          <option value="">— pick a version —</option>
          {versions.map((v) => (
            <option key={v.id} value={v.id}>
              V{v.version_number ?? v.id}
            </option>
          ))}
        </select>
      </div>
    </div>
  );
};

const PromptPreview: React.FC<{
  title: string;
  accent: "indigo" | "purple";
  blueprint: Blueprint | undefined;
  version: Version | undefined;
  blueprintSelected: boolean;
  versionSelected: boolean;
  loading: boolean;
}> = ({ title, accent, blueprint, version, blueprintSelected, versionSelected, loading }) => {
  const border = accent === "indigo" ? "border-indigo-500/40" : "border-purple-500/40";
  const tag = accent === "indigo" ? "text-indigo-300" : "text-purple-300";
  const dot = accent === "indigo" ? "bg-indigo-400" : "bg-purple-400";

  const header = (
    <div className="flex items-center justify-between gap-2">
      <div className={`text-[10px] font-bold uppercase tracking-widest ${tag} flex items-center gap-1.5`}>
        <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />
        {title}
      </div>
      {version && blueprint && (
        <div className="text-[10px] text-muted-foreground font-mono truncate max-w-[70%] text-right">
          {blueprint.name} · V{version.version_number ?? version.id}
        </div>
      )}
    </div>
  );

  let body: React.ReactNode;

  if (!blueprintSelected) {
    body = (
      <PreviewEmptyState
        icon={<FileText className="h-4 w-4" />}
        title="Pick a blueprint"
        hint="Select a blueprint above to load its saved prompts."
      />
    );
  } else if (loading) {
    body = (
      <div className="flex flex-col items-center justify-center gap-2 py-8 text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        <span className="text-[11px]">Loading saved prompts…</span>
      </div>
    );
  } else if (!versionSelected) {
    body = (
      <PreviewEmptyState
        icon={<FileText className="h-4 w-4" />}
        title="Pick a version"
        hint="Select a version above to preview its exact prompt content."
      />
    );
  } else if (!version) {
    body = (
      <div className="flex items-start gap-2 p-3 rounded-lg border border-rose-500/40 bg-rose-500/10 text-rose-300 text-[11px]">
        <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
        <span>
          This version could not be loaded. It may have been deleted. Pick a
          different version.
        </span>
      </div>
    );
  } else {
    const sys = (version.system_prompt || "").trim();
    const usr = (version.user_prompt || "").trim();
    body = (
      <div className="space-y-3">
        <PromptBlock label="System prompt" text={sys} />
        <PromptBlock label="User prompt / template" text={usr} />
      </div>
    );
  }

  return (
    <div className={`rounded-xl border bg-card/40 p-4 space-y-3 ${border}`}>
      {header}
      {body}
    </div>
  );
};

const PromptBlock: React.FC<{ label: string; text: string }> = ({ label, text }) => (
  <div className="space-y-1.5">
    <div className="flex items-center justify-between">
      <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">
        {label}
      </div>
      {text && (
        <div className="text-[10px] text-muted-foreground/70 font-mono">
          {text.length.toLocaleString()} chars
        </div>
      )}
    </div>
    <div
      className="rounded-lg border border-border/50 bg-card/70 px-3 py-2 text-[11px] font-mono text-foreground whitespace-pre-wrap break-words max-h-64 overflow-y-auto leading-relaxed"
      // Independent scrolling per block; preserves line breaks via whitespace-pre-wrap.
    >
      {text || (
        <span className="text-muted-foreground italic font-sans">
          (empty — this version has no {label.toLowerCase()})
        </span>
      )}
    </div>
  </div>
);

const PreviewEmptyState: React.FC<{
  icon: React.ReactNode;
  title: string;
  hint: string;
}> = ({ icon, title, hint }) => (
  <div className="flex flex-col items-center justify-center gap-1.5 py-8 text-center">
    <div className="text-muted-foreground">{icon}</div>
    <div className="text-xs font-semibold text-foreground">{title}</div>
    <div className="text-[10px] text-muted-foreground max-w-[220px] leading-relaxed">{hint}</div>
  </div>
);

const ResultsPanel: React.FC<{ data: EvaluationResponse }> = ({ data }) => {
  const a = data.prompt_a;
  const b = data.prompt_b;
  const failed = data.status === "failed" || !a || !b;

  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -8 }}
      transition={{ duration: 0.25 }}
      className="rounded-2xl border border-border/70 bg-card/60 backdrop-blur-xl p-5 space-y-5"
    >
      {failed ? (
        <div className="p-3 rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-300 text-xs flex items-start gap-2">
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
          <span>{data.error_message || "Evaluation failed."}</span>
        </div>
      ) : (
        <>
          {/* Winner banner */}
          <div className="flex flex-col md:flex-row items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="h-10 w-10 rounded-xl bg-gradient-to-tr from-indigo-600 to-purple-600 flex items-center justify-center text-white shadow-lg shadow-indigo-500/20">
                <Trophy className="h-5 w-5" />
              </div>
              <div>
                <div className="text-sm font-bold text-foreground">{winnerLabel(data.winner)}</div>
                <div className="text-[11px] text-muted-foreground flex items-center gap-2">
                  <span>Confidence: <span className={confidenceColor(data.confidence)}>{data.confidence || "—"}</span></span>
                  <span>·</span>
                  <span>Δ {data.score_difference?.toFixed(2) ?? "—"}</span>
                  <span>·</span>
                  <span>Mode: {data.mode}</span>
                </div>
              </div>
            </div>
            <div className="flex items-center gap-4 text-xs">
              <div className="flex flex-col items-center">
                <div className={`text-2xl font-black ${scoreTone(data.score_a, data.score_b, "A")}`}>
                  {data.score_a?.toFixed(1) ?? "—"}
                </div>
                <div className="text-[10px] text-muted-foreground uppercase tracking-wider">Prompt A</div>
              </div>
              <div className="text-muted-foreground text-xs">vs</div>
              <div className="flex flex-col items-center">
                <div className={`text-2xl font-black ${scoreTone(data.score_a, data.score_b, "B")}`}>
                  {data.score_b?.toFixed(1) ?? "—"}
                </div>
                <div className="text-[10px] text-muted-foreground uppercase tracking-wider">Prompt B</div>
              </div>
            </div>
          </div>

          {/* Verdict */}
          {data.verdict && (
            <div className="p-3 rounded-xl border border-indigo-500/30 bg-indigo-500/5 text-xs text-indigo-100 flex items-start gap-2">
              <CheckCircle2 className="h-4 w-4 text-indigo-400 shrink-0 mt-0.5" />
              <p className="leading-relaxed">{data.verdict}</p>
            </div>
          )}

          {/* Parameter bars */}
          <ParameterChart a={a} b={b} parameters={data.parameters} />

          {/* Strengths / weaknesses / suggestions */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <SidePanel label="Prompt A" report={a} tone="indigo" />
            <SidePanel label="Prompt B" report={b} tone="purple" />
          </div>

          {/* Performance outputs */}
          {data.mode === "performance" && data.outputs && data.test_inputs && (
            <div className="rounded-xl border border-border/60 bg-card/40 p-3 space-y-3">
              <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">
                Generated outputs
              </div>
              {data.test_inputs.map((input, i) => (
                <details key={i} className="rounded-lg border border-border/40 bg-card/60 px-3 py-2">
                  <summary className="text-xs font-semibold cursor-pointer">
                    Test case #{i + 1}: <span className="font-normal text-muted-foreground">{input.slice(0, 80)}{input.length > 80 ? "…" : ""}</span>
                  </summary>
                  <div className="mt-3 grid grid-cols-1 md:grid-cols-2 gap-3 text-[11px] font-mono">
                    <div className="rounded-lg border border-indigo-500/30 bg-indigo-500/5 p-2 whitespace-pre-wrap">
                      <div className="text-[10px] uppercase tracking-widest text-indigo-300 mb-1">Output A</div>
                      {data.outputs?.A?.[i] || "—"}
                    </div>
                    <div className="rounded-lg border border-purple-500/30 bg-purple-500/5 p-2 whitespace-pre-wrap">
                      <div className="text-[10px] uppercase tracking-widest text-purple-300 mb-1">Output B</div>
                      {data.outputs?.B?.[i] || "—"}
                    </div>
                  </div>
                </details>
              ))}
            </div>
          )}

          <div className="text-[10px] text-muted-foreground flex items-center justify-between pt-1 border-t border-border/40">
            <span>Judge: <span className="font-mono">{data.judge_model}</span> · provider: <span className="font-mono">{data.provider}</span></span>
            <span>{new Date(data.created_at).toLocaleString()}</span>
          </div>
        </>
      )}
    </motion.div>
  );
};

const ParameterChart: React.FC<{
  a: EvaluationPromptReport;
  b: EvaluationPromptReport;
  parameters: string[];
}> = ({ a, b, parameters }) => {
  const scoreMap = (report: EvaluationPromptReport) => {
    const map = new Map<string, { score: number; explanation: string }>();
    for (const p of report.parameter_scores) map.set(p.parameter, { score: p.score, explanation: p.explanation });
    return map;
  };
  const aMap = scoreMap(a);
  const bMap = scoreMap(b);

  return (
    <div className="space-y-2">
      <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">
        Parameter comparison
      </div>
      <div className="space-y-2">
        {parameters.map((p) => {
          const sa = aMap.get(p)?.score ?? 0;
          const sb = bMap.get(p)?.score ?? 0;
          const ea = aMap.get(p)?.explanation ?? "";
          const eb = bMap.get(p)?.explanation ?? "";
          return (
            <div key={p} className="rounded-lg border border-border/50 bg-card/40 px-3 py-2">
              <div className="flex items-center justify-between text-[11px] font-semibold">
                <span className="text-foreground">{p}</span>
                <span className="font-mono text-muted-foreground">
                  <span className={sa >= sb ? "text-indigo-300" : "text-muted-foreground"}>{sa.toFixed(1)}</span>
                  {" / "}
                  <span className={sb >= sa ? "text-purple-300" : "text-muted-foreground"}>{sb.toFixed(1)}</span>
                </span>
              </div>
              <div className="mt-1.5 h-2 bg-secondary/40 rounded-full overflow-hidden flex">
                <div
                  className="h-full bg-gradient-to-r from-indigo-600 to-indigo-400"
                  style={{ width: `${(sa / 20) * 100}%` }}
                  title={`A ${sa}`}
                />
                <div
                  className="h-full bg-gradient-to-r from-purple-600 to-purple-400"
                  style={{ width: `${(sb / 20) * 100}%` }}
                  title={`B ${sb}`}
                />
              </div>
              {(ea || eb) && (
                <details className="mt-1">
                  <summary className="text-[10px] text-muted-foreground cursor-pointer">Why</summary>
                  <div className="mt-1 grid grid-cols-1 md:grid-cols-2 gap-2 text-[11px] text-muted-foreground">
                    <div><span className="text-indigo-300 font-semibold">A:</span> {ea || "—"}</div>
                    <div><span className="text-purple-300 font-semibold">B:</span> {eb || "—"}</div>
                  </div>
                </details>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};

const SidePanel: React.FC<{
  label: string;
  report: EvaluationPromptReport;
  tone: "indigo" | "purple";
}> = ({ label, report, tone }) => {
  const border = tone === "indigo" ? "border-indigo-500/40" : "border-purple-500/40";
  return (
    <div className={`rounded-xl border ${border} bg-card/40 p-3 space-y-3`}>
      <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">
        {label} — {report.overall_score.toFixed(1)}/100
      </div>
      <Section title="Strengths" items={report.strengths} tone="emerald" />
      <Section title="Weaknesses" items={report.weaknesses} tone="rose" />
      <Section title="Suggestions" items={report.improvement_suggestions} tone="amber" icon={<Lightbulb className="h-3 w-3" />} />
    </div>
  );
};

const Section: React.FC<{
  title: string;
  items: string[];
  tone: "emerald" | "rose" | "amber";
  icon?: React.ReactNode;
}> = ({ title, items, tone, icon }) => {
  const color =
    tone === "emerald" ? "text-emerald-300" : tone === "rose" ? "text-rose-300" : "text-amber-300";
  if (!items?.length) return null;
  return (
    <div>
      <div className={`text-[10px] font-bold uppercase tracking-widest ${color} flex items-center gap-1`}>
        {icon} {title}
      </div>
      <ul className="mt-1 space-y-1 text-[11px] text-muted-foreground">
        {items.map((s, i) => (
          <li key={i} className="flex items-start gap-1.5">
            <span className={`shrink-0 ${color}`}>•</span>
            <span>{s}</span>
          </li>
        ))}
      </ul>
    </div>
  );
};

export default Evaluate;
