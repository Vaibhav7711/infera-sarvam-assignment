import Markdown, { Components } from "react-markdown";

// Model prose is rendered as Markdown with raw HTML disabled (skipHtml) and no rehype plugins,
// so neither markup nor scripts from model output reach the DOM.
const components: Components = {
  h1: ({ children }) => <p className="pt-1 font-semibold text-zinc-900">{children}</p>,
  h2: ({ children }) => <p className="pt-1 font-semibold text-zinc-900">{children}</p>,
  h3: ({ children }) => <p className="pt-1 font-semibold text-zinc-900">{children}</p>,
  h4: ({ children }) => <p className="pt-1 font-semibold text-zinc-900">{children}</p>,
  p: ({ children }) => <p>{children}</p>,
  ul: ({ children }) => <ul className="list-disc space-y-1 pl-5">{children}</ul>,
  ol: ({ children }) => <ol className="list-decimal space-y-1 pl-5">{children}</ol>,
  strong: ({ children }) => <strong className="font-semibold text-zinc-900">{children}</strong>,
  code: ({ children }) => <code className="rounded bg-zinc-100 px-1 py-0.5 font-mono text-[13px]">{children}</code>,
  pre: ({ children }) => <pre className="overflow-x-auto rounded-md bg-zinc-50 p-3 text-[13px]">{children}</pre>,
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer noopener" className="font-medium text-indigo-700 hover:underline">
      {children}
    </a>
  ),
  img: () => null,
};

export function Prose({ text }: { text: string }) {
  return (
    <div className="max-w-3xl space-y-2 text-[15px] leading-relaxed text-zinc-800">
      <Markdown skipHtml components={components}>
        {text}
      </Markdown>
    </div>
  );
}
