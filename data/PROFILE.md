# Trace replay dataset profile

Profiled from the unchanged bundled Parquet file at the pinned upstream
revision. There are 2,932 rows, 30 columns, and 2,932 distinct `run_id` values.
Every column has zero null values. A zero metric can still signal unavailable
or suspicious data.

| Column | Type | Distinct | Zero values | Observed range or meaning |
| --- | --- | ---: | ---: | --- |
| `run_id` | text | 2,932 | — | Unique benchmark run ID |
| `model` | text | 9 | — | Supported model |
| `model_family` | text | 4 | — | Llama, Qwen, Mixtral, GPT-OSS |
| `hardware` | text | 14 | — | GPU configuration |
| `engine` | text | 2 | — | vLLM or SGLang |
| `tensor_parallelism` | integer | 4 | 0 | 1–8 |
| `profile` | text | 17 | — | Workload profile |
| `concurrency` | integer | 6 | 0 | 1–80 |
| `num_requests` | integer | 16 | 0 | 30–6,993 |
| `duration_s` | float | 2,932 | 0 | 0.763–18,365.712 |
| `request_throughput` | float | 2,932 | 0 | 0.005–86.180 |
| `input_token_throughput` | float | 2,897 | 36 | 0–315,483.556 |
| `output_token_throughput` | float | 2,897 | 36 | 0–7,746.216 |
| `total_token_throughput` | float | 2,897 | 36 | 0–316,942.173 |
| `mean_ttft_ms` | float | 2,897 | 36 | 0–190,182.186 |
| `median_ttft_ms` | float | 2,897 | 36 | 0–232,370.187 |
| `p90_ttft_ms` | float | 2,897 | 36 | 0–242,800.488 |
| `p99_ttft_ms` | float | 2,897 | 36 | 0–248,955.212 |
| `mean_tpot_ms` | float | 2,897 | 36 | 0–697.507 |
| `median_tpot_ms` | float | 2,897 | 36 | 0–819.041 |
| `p90_tpot_ms` | float | 2,897 | 36 | 0–2,478.336 |
| `p99_tpot_ms` | float | 2,897 | 36 | 0–4,607.947 |
| `mean_itl_ms` | float | 2,874 | 59 | 0–671.592 |
| `median_itl_ms` | float | 2,874 | 59 | 0–989.926 |
| `p90_itl_ms` | float | 2,874 | 59 | 0–1,011.154 |
| `p99_itl_ms` | float | 2,874 | 59 | 0–9,565.243 |
| `mean_e2el_ms` | float | 2,932 | 0 | 2.755–262,405.816 |
| `median_e2el_ms` | float | 2,932 | 0 | 2.151–275,452.997 |
| `p90_e2el_ms` | float | 2,932 | 0 | 2.559–294,348.624 |
| `p99_e2el_ms` | float | 2,932 | 0 | 16.654–300,054.171 |

## Quality findings

- 36 runs have zero token throughput and zero TTFT/TPOT summaries.
- 59 runs have zero ITL summaries, including those 36.
- 724 runs have `request_throughput * duration_s / num_requests < 0.999`.
  This suggests partial completion but does not reveal exact failure counts.
- 113 runs have approximate BF16 model weights larger than the GPU memory
  listed on the dataset card. Offloading or other undocumented setup details
  could explain them. GPT-OSS is excluded from this estimate because the card
  describes a different weight format.
- 2,060 runs pass the current base recommendation checks after overlap between
  flags is accounted for. A zero ITL further excludes a run only for an ITL
  constrained recommendation.
- No run has a null value in any source column, and no run has nonpositive
  request throughput or P99 end-to-end latency.
- Seven workload profiles have zero validated runs under the conservative
  recommendation policy: `swebench-multiturn-short`,
  `swebench-multiturn-medium`, `terminalbench-multiturn-short`,
  `terminalbench-multiturn-medium`, `osworld-multiturn-short`,
  `osworld-multiturn-medium`, and `osworld-multiturn-long`. For
  `Llama-3.1-8B` with `osworld-multiturn-short`, all 32 raw runs are excluded.
  The analytical service reports `insufficient_evidence` for this case.

The upstream card says summaries use successful requests and configurations
below a 75% completion threshold were excluded. It does not provide raw
success/failure counts for each `trace_replay` row. Cost data is absent.
