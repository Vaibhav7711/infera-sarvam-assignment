import { Check, ChevronRight, Copy } from "lucide-react";
import { ReactNode, useId, useState } from "react";

export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(" ");
}

type Tone = "ok" | "warn" | "neutral" | "error" | "accent";

const TONES: Record<Tone, string> = {
  ok: "bg-emerald-50 text-emerald-700 ring-emerald-600/15",
  warn: "bg-amber-50 text-amber-800 ring-amber-600/20",
  neutral: "bg-zinc-100 text-zinc-700 ring-zinc-500/15",
  error: "bg-rose-50 text-rose-700 ring-rose-600/15",
  accent: "bg-indigo-50 text-indigo-700 ring-indigo-600/15",
};

export function Pill({ tone = "neutral", children, className }: { tone?: Tone; children: ReactNode; className?: string }) {
  return (
    <span
      className={cx(
        "inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset",
        TONES[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

export function Chip({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-md border border-zinc-200 bg-white px-2 py-1 text-xs font-medium text-zinc-700">
      {children}
    </span>
  );
}

export function Disclosure({
  title,
  meta,
  icon,
  children,
  defaultOpen = false,
}: {
  title: string;
  meta?: ReactNode;
  icon?: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const panel = useId();
  return (
    <div className="rounded-lg border border-zinc-200 bg-white">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panel}
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center gap-2 rounded-lg px-3 py-2.5 text-left text-sm text-zinc-700 hover:bg-zinc-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600"
      >
        <ChevronRight
          aria-hidden
          className={cx("size-4 shrink-0 text-zinc-400 transition-transform", open && "rotate-90")}
        />
        {icon}
        <span className="font-medium">{title}</span>
        {meta && <span className="ml-auto truncate pl-3 text-xs text-zinc-500">{meta}</span>}
      </button>
      {open && (
        <div id={panel} className="border-t border-zinc-100 px-3 py-3">
          {children}
        </div>
      )}
    </div>
  );
}

export function CopyButton({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      aria-label={copied ? "Copied" : label}
      title={label}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(value);
          setCopied(true);
          setTimeout(() => setCopied(false), 1400);
        } catch {
          /* clipboard unavailable: the value remains selectable */
        }
      }}
      className="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700 focus-visible:outline-2 focus-visible:outline-indigo-600"
    >
      {copied ? <Check className="size-3.5 text-emerald-600" aria-hidden /> : <Copy className="size-3.5" aria-hidden />}
    </button>
  );
}

export function RunId({ id }: { id: string }) {
  return (
    <span className="inline-flex items-center gap-0.5">
      <code className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[12px] text-zinc-700">{id}</code>
      <CopyButton value={id} label={`Copy run ID ${id}`} />
    </span>
  );
}

export function Metric({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="min-w-0">
      <dt className="truncate text-xs text-zinc-500">{label}</dt>
      <dd className="mt-0.5 truncate text-[15px] font-semibold tabular-nums text-zinc-900">{value}</dd>
      {hint && <dd className="truncate text-xs text-zinc-500">{hint}</dd>}
    </div>
  );
}

export function SectionLabel({ icon, children }: { icon?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-zinc-500">
      {icon}
      {children}
    </div>
  );
}
