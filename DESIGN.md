# Design decisions

**Database: embedded DuckDB over the bundled Parquet file.**
- *Question it serves:* "Find the cheapest Llama-3.1-8B chat-medium deployment
  with at least 5 requests/s and P99 TTFT under 200 ms."
- *Why it fits:* answering means filtering one model and profile across 2,932
  runs, applying quality flags, keeping runs that meet several numeric
  thresholds, joining a price table and ranking by cost. That is a columnar
  analytical query, and DuckDB reads the upstream Parquet file unchanged. On
  first start the MCP server imports it into raw, quality-flagged and validated
  views. No separate database service is needed, so Compose stays at two
  services.
- *Trade-off:* the data is a read-only snapshot in one process. There are no
  concurrent writers, no incremental ingestion, and new benchmark data means
  rebuilding the file.

**Evidence over prose: numbers in the UI come only from tool results.**
- *Choice:* the backend returns structured `evidence` (allow-listed rows,
  selection counts, warnings, assumptions). The React client builds its
  recommendation cards, ranked tables, cost breakdowns and coverage tables from
  that evidence. The model's text appears only as an `explanation`, and is
  withheld when it contains numbers or ranking claims that the evidence already
  covers.
- *What led to it:* while testing, models attributed one run's latency to
  another configuration, invented prices, and suggested profile names that are
  not in the catalog. Grounding checks catch some of this, but a card rendered
  from evidence cannot misquote a value.
- *Trade-off:* answers read less conversationally. A useful qualitative remark
  that happens to contain a digit is dropped. Every new result shape needs
  client code rather than coming free with model text.

**Also chosen:**
- *Explicit providers.* Sarvam is the default, Groq is for temporary
  development and scripted mode is the offline demo. There is never an
  automatic fallback: a demo that silently answered from scripts would
  misrepresent what the model did.
- *Committed analysis state.* A follow-up such as "tighten TTFT to 150 ms" is
  stored as structured constraints, and is committed only when a turn
  completes. Rate limits and tool failures therefore never leave a half-applied
  analysis.

**Deliberately left out: price estimation for unpriced hardware.**
- The dataset has no rental rates, and the snapshot prices only single A100-40GB
  and H100 configurations.
- Scaling those rates to multi-GPU nodes, or filling gaps from list prices,
  would rank configurations on invented numbers.
- Infera reports *partial price coverage* and names the unpriced hardware
  instead.
- Supplier rates can still be supplied explicitly through the CLI `/price`
  command or the direct analytical API, never by the model.
