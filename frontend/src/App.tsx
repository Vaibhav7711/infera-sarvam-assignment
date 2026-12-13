import { FlaskConical, Menu, Plus, RotateCcw } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { AppInfo, Scenario, api } from "./api";
import { TurnView } from "./components/Message";
import { Logo, Sidebar } from "./components/Sidebar";
import { Composer, EmptyState, scenarioBlocked } from "./components/Workspace";
import { Pill } from "./components/ui";
import { useConversations } from "./store";

const COLLAPSE_KEY = "infera.sidebar.collapsed";

export default function App() {
  const [info, setInfo] = useState<AppInfo | null>(null);
  const [infoError, setInfoError] = useState(false);
  const [ready, setReady] = useState<{ ok: boolean; detail: string; tools?: number } | null>(null);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(COLLAPSE_KEY) === "1");
  const [mobileOpen, setMobileOpen] = useState(false);
  const [resetError, setResetError] = useState<string | null>(null);
  const store = useConversations(info?.provider.mode ?? null);
  const scroller = useRef<HTMLDivElement>(null);

  const loadInfo = useCallback(async () => {
    try {
      const next = await api.info();
      setInfo(next);
      setInfoError(false);
      return next;
    } catch {
      setInfoError(true);
      return null;
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    const poll = async () => {
      const status = await api.ready();
      if (cancelled) return;
      setReady(status);
      if (!info?.dataset) await loadInfo();
    };
    poll();
    const timer = setInterval(poll, 20000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [info?.dataset, loadInfo]);

  useEffect(() => localStorage.setItem(COLLAPSE_KEY, collapsed ? "1" : "0"), [collapsed]);

  const current = store.current;
  const lastEntry = current?.entries[current.entries.length - 1];
  const lastPending = lastEntry?.type === "turn" && lastEntry.pending;
  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    if (!lastEntry) {
      el.scrollTo({ top: 0 }); // an empty conversation keeps its introduction at the top
      return;
    }
    if (lastEntry.type === "notice" || lastPending) {
      el.scrollTo({ top: el.scrollHeight, behavior: "smooth" }); // follow the question while it is answered
      return;
    }
    // A finished answer starts at the top of the viewport so its lead and primary result are visible.
    const answer = document.getElementById(`answer-${lastEntry.id}`);
    if (!answer) return;
    const top = answer.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop - 16;
    el.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
  }, [lastEntry?.id, lastPending, current?.id]);

  useEffect(() => setResetError(null), [current?.id]);

  // A finished turn is fresh evidence about service health; do not wait for the next poll.
  const wasPending = useRef(false);
  useEffect(() => {
    if (wasPending.current && !store.pending) api.ready().then(setReady);
    wasPending.current = store.pending;
  }, [store.pending]);

  const provider = info?.provider;
  const scripted = provider?.mode === "scripted";
  // A transcript created under another provider mode cannot continue: its server session belonged to that mode.
  const archived = Boolean(current && provider && current.providerMode !== provider.mode);
  const unconfigured = provider && !provider.configured;
  const disabledReason = !info
    ? infoError
      ? "The Infera service is not reachable."
      : "Connecting…"
    : unconfigured
      ? `${provider!.label} is not configured. Set its API key and restart the chat service.`
      : archived
        ? "This conversation used a different provider mode. Start a new conversation."
        : null;
  const disabled = Boolean(disabledReason);

  const ask = (text: string) => store.send(text);
  // A scripted follow-up cannot be retried once its prerequisite analysis is gone.
  const retryBlocked = (scenario?: string) => {
    const s = info?.scenarios.find((item) => item.name === scenario);
    return Boolean(s && scenarioBlocked(s, current?.activeAnalysis ?? null));
  };
  const runScenario = (s: Scenario) => store.send(s.prompt, s.name);
  const newConversation = () => {
    store.startNew();
    setMobileOpen(false);
  };

  return (
    <div className="relative flex h-dvh overflow-clip bg-white text-zinc-900">
      <a
        href="#composer"
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2 focus:shadow"
      >
        Skip to question box
      </a>
      <Sidebar
        info={info}
        infoError={infoError}
        ready={ready}
        conversations={store.conversations}
        currentId={current?.id ?? null}
        collapsed={collapsed}
        mobileOpen={mobileOpen}
        onToggleCollapse={() => setCollapsed((v) => !v)}
        onCloseMobile={() => setMobileOpen(false)}
        onNew={newConversation}
        onSelect={(id) => {
          store.select(id);
          setMobileOpen(false);
        }}
        onDelete={store.remove}
      />

      <main className="flex min-w-0 flex-1 flex-col overflow-clip">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-zinc-200 px-3 sm:px-5">
          <button
            type="button"
            onClick={() => setMobileOpen(true)}
            className="rounded-md p-1.5 text-zinc-600 hover:bg-zinc-100 focus-visible:outline-2 focus-visible:outline-indigo-600 lg:hidden"
            aria-label="Open sidebar"
          >
            <Menu className="size-5" aria-hidden />
          </button>
          <div className="lg:hidden">
            <Logo compact />
          </div>
          <h2 className="min-w-0 flex-1 truncate text-sm font-medium text-zinc-800">{current ? current.title : "New conversation"}</h2>
          {scripted && (
            <span className="hidden sm:block">
              <Pill tone="accent">
                <FlaskConical className="size-3" aria-hidden /> Scripted Demo Mode
              </Pill>
            </span>
          )}
          {provider && !scripted && (
            <span className="hidden sm:block">
              <Pill tone={provider.configured ? "neutral" : "error"}>
                {provider.label}
                {provider.model ? ` · ${provider.model}` : ""}
              </Pill>
            </span>
          )}
          {current?.sessionId && !archived && (
            <button
              type="button"
              disabled={store.pending || !current.activeAnalysis}
              onClick={async () => setResetError(await store.resetAnalysis())}
              className="inline-flex items-center gap-1.5 rounded-md border border-zinc-200 px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 focus-visible:outline-2 focus-visible:outline-indigo-600 disabled:cursor-not-allowed disabled:text-zinc-400"
              title="Clear the active constraints and selection for this conversation"
            >
              <RotateCcw className="size-3.5" aria-hidden /> <span className="hidden sm:inline">Reset analysis</span>
            </button>
          )}
          <button
            type="button"
            onClick={newConversation}
            className="inline-flex items-center gap-1.5 rounded-md bg-indigo-700 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600 lg:hidden"
            aria-label="New conversation"
          >
            <Plus className="size-3.5" aria-hidden />
          </button>
        </header>

        {scripted && (
          <div className="border-b border-indigo-100 bg-indigo-50/60 px-4 py-2 text-center text-xs text-indigo-900 sm:hidden">
            Scripted Demo Mode — fixed scenarios, real benchmark results
          </div>
        )}

        <div ref={scroller} className="relative min-h-0 flex-1 overflow-y-auto">
          {!current || current.entries.length === 0 ? (
            <EmptyState info={info} disabled={disabled || store.pending} onAsk={ask} onScenario={runScenario} />
          ) : (
            <div className="mx-auto w-full max-w-5xl space-y-10 px-4 py-8 sm:px-6">
              {current.entries.map((entry) =>
                entry.type === "notice" ? (
                  <div key={entry.id} className="flex items-center gap-3 text-xs text-zinc-500" role="status">
                    <span className="h-px flex-1 bg-zinc-200" />
                    {entry.kind === "reset"
                      ? "Analysis reset — constraints and selection cleared"
                      : "New server session — earlier analysis context is no longer available"}
                    <span className="h-px flex-1 bg-zinc-200" />
                  </div>
                ) : (
                  <TurnView
                    key={entry.id}
                    turn={entry}
                    providerLabel={provider?.label ?? "the model"}
                    canRetry={!disabled && !store.pending && !retryBlocked(entry.scenario)}
                    onRetry={() => store.send(entry.question, entry.scenario, entry.id)}
                  />
                ),
              )}
            </div>
          )}
        </div>

        <div className="shrink-0 bg-gradient-to-t from-white via-white to-white/0 pt-2">
          {resetError && (
            <p className="mx-auto max-w-3xl px-6 pb-2 text-xs text-rose-700" role="alert">
              {resetError}
            </p>
          )}
          <Composer
            info={info}
            disabled={disabled}
            disabledReason={disabledReason}
            pending={store.pending}
            active={archived ? null : current?.activeAnalysis ?? null}
            onSend={ask}
            onScenario={runScenario}
          />
        </div>
      </main>
    </div>
  );
}
