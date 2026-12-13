import { Database, MessageSquare, PanelLeftClose, PanelLeftOpen, Plus, Trash2, X } from "lucide-react";
import { AppInfo } from "../api";
import { int } from "../format";
import { Conversation } from "../store";
import { cx } from "./ui";

export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <svg viewBox="0 0 32 32" className="size-7 shrink-0" aria-hidden>
        <rect width="32" height="32" rx="7" fill="#4338ca" />
        <path d="M9 22V10m7 12v-7m7 7V13" stroke="#fff" strokeWidth="3" strokeLinecap="round" />
      </svg>
      {!compact && <span className="text-[15px] font-semibold tracking-tight text-zinc-900">Infera</span>}
    </div>
  );
}

function relative(ts: number): string {
  const minutes = Math.round((Date.now() - ts) / 60000);
  if (minutes < 1) return "Just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return new Date(ts).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function StatusDot({ state }: { state: "ok" | "warn" | "error" | "unknown" }) {
  return (
    <span
      aria-hidden
      className={cx(
        "inline-block size-2 shrink-0 rounded-full",
        state === "ok" && "bg-emerald-500",
        state === "warn" && "bg-amber-500",
        state === "error" && "bg-rose-500",
        state === "unknown" && "bg-zinc-300",
      )}
    />
  );
}

interface Props {
  info: AppInfo | null;
  infoError: boolean;
  ready: { ok: boolean; detail: string; tools?: number } | null;
  conversations: Conversation[];
  currentId: string | null;
  collapsed: boolean;
  mobileOpen: boolean;
  onToggleCollapse: () => void;
  onCloseMobile: () => void;
  onNew: () => void;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
}

export function Sidebar(p: Props) {
  const provider = p.info?.provider;
  const dataset = p.info?.dataset;
  const providerState = !provider ? "unknown" : !provider.configured ? "error" : provider.mode === "scripted" ? "warn" : "ok";
  const mcpState = !p.ready ? "unknown" : p.ready.ok ? "ok" : "error";

  if (p.collapsed) {
    return (
      <aside className="hidden w-[60px] shrink-0 flex-col items-center gap-2 border-r border-zinc-200 bg-zinc-50/80 py-3 lg:flex" aria-label="Sidebar">
        <Logo compact />
        <button
          type="button"
          onClick={p.onToggleCollapse}
          className="mt-2 rounded-md p-2 text-zinc-500 hover:bg-zinc-200/60 hover:text-zinc-800 focus-visible:outline-2 focus-visible:outline-indigo-600"
          aria-label="Expand sidebar"
          title="Expand sidebar"
        >
          <PanelLeftOpen className="size-4" aria-hidden />
        </button>
        <button
          type="button"
          onClick={p.onNew}
          className="rounded-md p-2 text-zinc-500 hover:bg-zinc-200/60 hover:text-zinc-800 focus-visible:outline-2 focus-visible:outline-indigo-600"
          aria-label="New conversation"
          title="New conversation"
        >
          <Plus className="size-4" aria-hidden />
        </button>
        <div className="mt-auto flex flex-col items-center gap-2 pb-1" title={`Provider: ${provider?.label ?? "unknown"}; Analytics: ${p.ready?.detail ?? "checking"}`}>
          <StatusDot state={providerState} />
          <StatusDot state={mcpState} />
        </div>
      </aside>
    );
  }

  const body = (
    <>
      <div className="flex items-center justify-between px-4 pb-3 pt-4">
        <Logo />
        <button
          type="button"
          onClick={p.onToggleCollapse}
          className="hidden rounded-md p-1.5 text-zinc-500 hover:bg-zinc-200/60 hover:text-zinc-800 focus-visible:outline-2 focus-visible:outline-indigo-600 lg:block"
          aria-label="Collapse sidebar"
          title="Collapse sidebar"
        >
          <PanelLeftClose className="size-4" aria-hidden />
        </button>
        <button
          type="button"
          onClick={p.onCloseMobile}
          className="rounded-md p-1.5 text-zinc-500 hover:bg-zinc-200/60 focus-visible:outline-2 focus-visible:outline-indigo-600 lg:hidden"
          aria-label="Close sidebar"
        >
          <X className="size-4" aria-hidden />
        </button>
      </div>
      <div className="px-3">
        <button
          type="button"
          onClick={p.onNew}
          className="flex w-full items-center gap-2 rounded-lg border border-zinc-200 bg-white px-3 py-2 text-sm font-medium text-zinc-800 shadow-xs hover:border-zinc-300 hover:bg-zinc-50 focus-visible:outline-2 focus-visible:outline-indigo-600"
        >
          <Plus className="size-4 text-zinc-500" aria-hidden />
          New conversation
        </button>
      </div>

      <nav className="mt-5 min-h-0 flex-1 overflow-y-auto px-3" aria-label="Recent conversations">
        <p className="px-2 text-xs font-medium text-zinc-500">Recent</p>
        {p.conversations.length === 0 ? (
          <p className="px-2 py-2 text-sm text-zinc-400">No conversations yet.</p>
        ) : (
          <ul className="mt-1 space-y-0.5">
            {p.conversations.map((c) => (
              <li key={c.id} className="group relative">
                <button
                  type="button"
                  onClick={() => p.onSelect(c.id)}
                  aria-current={c.id === p.currentId ? "page" : undefined}
                  className={cx(
                    "flex w-full items-start gap-2 rounded-md px-2 py-1.5 pr-8 text-left text-sm focus-visible:outline-2 focus-visible:outline-indigo-600",
                    c.id === p.currentId ? "bg-white text-zinc-900 shadow-xs ring-1 ring-zinc-200" : "text-zinc-700 hover:bg-zinc-200/50",
                  )}
                >
                  <MessageSquare className="mt-0.5 size-3.5 shrink-0 text-zinc-400" aria-hidden />
                  <span className="min-w-0">
                    <span className="block truncate">{c.title}</span>
                    <span className="block text-xs text-zinc-500">
                      {relative(c.updatedAt)}
                      {c.providerMode === "scripted" ? " · scripted" : ""}
                    </span>
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => p.onDelete(c.id)}
                  className="absolute right-1 top-1.5 rounded p-1 text-zinc-400 opacity-0 hover:bg-zinc-200 hover:text-zinc-700 focus-visible:opacity-100 focus-visible:outline-2 focus-visible:outline-indigo-600 group-hover:opacity-100"
                  aria-label={`Delete conversation: ${c.title}`}
                  title="Delete from this browser"
                >
                  <Trash2 className="size-3.5" aria-hidden />
                </button>
              </li>
            ))}
          </ul>
        )}
      </nav>

      <div className="space-y-4 border-t border-zinc-200 px-5 py-4 text-sm">
        <section aria-label="Dataset">
          <p className="flex items-center gap-1.5 text-xs font-medium text-zinc-500">
            <Database className="size-3.5" aria-hidden /> Dataset
          </p>
          {dataset ? (
            <div className="mt-1.5 space-y-0.5 text-zinc-700">
              <p className="font-medium text-zinc-900">{dataset.name}</p>
              <p className="tabular-nums">
                {int(dataset.total_runs)} runs · {int(dataset.validated_runs)} validated
              </p>
              <p className="text-xs tabular-nums text-zinc-500">
                {dataset.models} models · {dataset.hardware} hardware · {dataset.profiles} profiles
              </p>
            </div>
          ) : (
            <p className="mt-1.5 text-zinc-500">{p.infoError ? "Unavailable" : "Loading…"}</p>
          )}
        </section>
        <section aria-label="Connection status" className="space-y-1.5">
          <div className="flex items-start gap-2">
            <span className="mt-1.5">
              <StatusDot state={providerState} />
            </span>
            <div className="min-w-0">
              <p className="text-zinc-900">{provider ? provider.label : "Provider"}</p>
              <p className="truncate text-xs text-zinc-500">
                {!provider ? "Checking…" : !provider.configured ? "API key not configured" : provider.model ?? "Fixed offline scenarios"}
              </p>
            </div>
          </div>
          <div className="flex items-start gap-2">
            <span className="mt-1.5">
              <StatusDot state={mcpState} />
            </span>
            <div className="min-w-0">
              <p className="text-zinc-900">MCP analytics</p>
              <p className="truncate text-xs text-zinc-500">
                {!p.ready
                  ? "Checking…"
                  : p.ready.ok
                    ? `Connected${p.ready.tools ? ` · ${p.ready.tools} read-only tools` : ""}`
                    : p.ready.detail}
              </p>
            </div>
          </div>
        </section>
      </div>
    </>
  );

  return (
    <>
      <aside className="hidden w-[272px] shrink-0 flex-col border-r border-zinc-200 bg-zinc-50/80 lg:flex" aria-label="Sidebar">
        {body}
      </aside>
      {p.mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Sidebar">
          <div className="absolute inset-0 bg-zinc-900/30" onClick={p.onCloseMobile} aria-hidden />
          <aside className="absolute inset-y-0 left-0 flex w-[min(300px,86vw)] flex-col bg-zinc-50 shadow-xl">{body}</aside>
        </div>
      )}
    </>
  );
}
