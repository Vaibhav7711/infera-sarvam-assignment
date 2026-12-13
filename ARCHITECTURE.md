# Infera architecture and implementation checklist

## User and decision

An ML platform engineer uses recorded inference benchmarks to shortlist measured
serving configurations for further testing. The user selects a model, workload,
and performance constraints. Results identify measured runs and expose data
quality warnings. They do not claim production capacity, model quality, or
unmeasured cost.

## Current architecture decisions

1. **Source and storage.** Bundle the original AgentPerfBench `trace_replay`
   Parquet file and import it into embedded DuckDB on first startup. Its 2,932
   run summaries meet the assignment's record requirement. DuckDB supports
   controlled analytical queries without an external database service. The
   accepted trade-off is that this is a fixed benchmark snapshot.
2. **Quality.** Keep every source row in `benchmarks_raw`. The
   `benchmark_quality` view exposes metric flags, an inferred completion
   fraction, and an approximate BF16 weight-memory check based on the dataset
   card's model and GPU specifications. `benchmarks_validated` excludes runs
   with zero token/first-token metrics, evidence of incomplete requests, or
   approximate weights above listed GPU memory for recommendation use. Queries
   can still inspect all raw runs. A zero ITL blocks only ITL-constrained
   operations. Completion and memory flags are inferences, not proof of a
   failed benchmark or impossible execution. CPU offloading is undocumented.
3. **Prices.** The dataset contains no rental rates. A pricing table starts
   empty and accepts explicitly sourced rates. Request-supplied rates may
   override stored rates. A cost ranking reports its coverage and cannot claim
   to be globally cheapest when eligible hardware lacks a price.
   Rates refer to the entire named hardware configuration, including its GPU
   count. No default price is bundled.
4. **Analytical boundary.** Domain functions return structured, bounded results
   from parameterized DuckDB queries. Future MCP tools will call these
   functions. The model will select tools, while the domain layer performs
   arithmetic and filtering.
5. **Backend topology.** The planned FastAPI chat service and independent MCP
   server are the two backend services. The MCP server owns DuckDB. The chat
   service will connect over Streamable HTTP and keep the Sarvam key private.
6. **Table scope.** Model and hardware specifications have small source-backed
   tables because they support quality checks. Workload profiles are already
   named in the raw rows, and deployment metrics are derived from each run and
   a stated price. Separate tables for those would duplicate source data.

## Alternatives and trade-offs

- Direct Parquet scans are possible, but a persisted DuckDB import gives the
  service a stable startup check and an explicit place for quality views and
  sourced prices.
- A general SQL tool would provide open-ended queries but would make the model
  responsible for query correctness. Domain-specific MCP tools can validate
  inputs and return compact evidence.
- A cost estimate based on guessed GPU prices would appear complete while
  hiding an unsupported assumption. Cost analysis requires explicit rates.

## Priority checklist

- [x] Inspect the empty workspace and assignment.
- [x] Pin and bundle the original `trace_replay` dataset.
- [x] Profile source columns and audit quality findings.
- [x] Initialize DuckDB idempotently and expose quality views.
- [x] Build catalog, filtered retrieval, cost calculations, and recommendation.
- [x] Test source validation, analytics, and rule behavior offline.
- [ ] Expose domain functions through a real MCP server.
- [ ] Implement the Sarvam adapter and bounded model-selected tool loop.
- [ ] Deliver a browser client, Compose startup, README, demo, and interview check.

## Questions for the next architecture checkpoint

- Which MCP tool boundaries give the model enough flexibility without large
  overlapping schemas?
- What independently sourced pricing data, if any, should be bundled?
- Which run quality flags should be visible by default in the interface?
