# Cetra observation kernel

Development proposal. Rules `cetra.kernel/0.1.0-dev.3`. Input [request/1](schemas/cetra-kernel/request.schema.json), output [result/1](schemas/cetra-kernel/result.schema.json). This is a separate contract from the versioned tomato samples.

## 1. Scope and entry points

An upstream owner supplies **one authorized snapshot**. Resolve effective revisions, withdrawals, permissions and identity mappings before use. Never combine data from multiple tenants by comparing their local IDs. Timestamps of receipt and `as_of` are outside this protocol. The kernel has no clock, history store, model calls, or network lookup.

- `decide(request)` accepts the versioned JSON envelope. A request contains exactly one question and an array of canonical observations. Optional keys are `profiles`, `pair`, and `window`. Unknown keys, wrong schema versions, null selectors and unknown questions are errors. Use `python3 -m cetra_kernel run -` for one request on stdin and one full result on stdout.
- `evaluate(rows, question, *, profiles=None, pair=None, window=None)` is the native equivalent. `inspect(rows, questions=None, ...)` prepares the snapshot once and evaluates each requested question separately. Pair selectors apply to comparisons, windows to time means. With no questions supplied the library suggests relevant questions by entity, statistic and metric kind. This suggestion list is advisory. Request a named question when behavior must be pinned.
- `read(path, mapping=None)` is an optional local adapter. A malformed file raises `InputError` with field or row diagnostics. The decision protocol begins after successful import. A file with no observations produces no answer.

A hold for one question must never be converted into the value of another question. The same inputs under the same rule and definition versions must yield the same result under row permutations and exact replay. JSON object order has no meaning.

## 2. From source fields to observations

A mapping contains an immutable `id`, a destination-to-source `fields` dictionary, and optionally `constants`, `snapshot`, `items` and `layout`. Source columns are literal in CSV and dot-separated paths in JSON objects. `items` selects a JSON array. Reject unknown destinations and overlapping field/constant definitions. Never execute expressions from a mapping. Empty cells do not establish conditions. Zero is a value. A missing scalar must carry `missing_reason`. Ignore unselected columns only. Never skip a malformed row to obtain a comparison.

Default layout `observations` emits one observation per data row. Each `ref` identifies one immutable source value, including its namespace, item, revision and field when applicable. Without a source reference, assign a data-row coordinate within an explicit immutable snapshot. Renumbering rows creates a new snapshot. Never use the coordinate as a subject or survey ID.

Layout `readings` requires explicit `ref`, `group`, `survey`, `member`, and `value` source fields. Group by the declared output reference alone. All metadata apart from row reference, group, member and value must agree within a group. Use a common survey day or interval when appropriate. Reject missing readings and conflicting duplicates. Keep repeated measurements with distinct source references, sorted by reference. Retain `source_refs`. Groups default to `round_local` identity. No time proximity heuristic or text inference is allowed.

## 3. Definitions, quantities and evidence

[Built-in metrics](cetra_kernel/metrics.json) and request extensions share one profile shape. Definitions are immutable by convention. A caller must preserve the exact mapping and profile versions with the snapshot. A profile cannot override a built-in or an earlier entry in the same request. No extension is retained after the call.

| Profile field | Meaning |
|---|---|
| `metric` | Opaque versioned semantic identifier, e.g. `insects_on_card@1`. An unregistered identifier is invalid. |
| `entity` | Unit of aggregation, e.g. plant or trap. Must match the observation's `over`. The reserved entity `time` is for interval measurements. |
| `kind` | `count` and `amount` permit additive totals of nonnegative quantities. Counts are whole except for reported means. `measurement` permits averages and reported comparisons, with optional `nonnegative`. A unit alone never permits addition. |
| `unit`, `conversions` | Canonical unit and a map of input units to positive decimal multiplication factors. Identity for the canonical unit. Counts do not allow scale factors. No offsets, density conversions, or estimated weights. |
| `requires` | Nonempty list of required scope dimensions for comparisons on matched populations, sample averages or interval means. Every other supplied dimension must also agree. |
| `limits` | Caveats such as `not_new_arrivals` to accompany the applicable answer. |

An observation contains a reference, mapping ID, metric, unit, statistic and entity. Use decimal strings (up to 24 whole and 18 fractional digits) or integer tokens (up to 24 digits, also for sample sizes). The mapped JSON adapter can read ordinary unquoted decimal measurements without converting identifiers to strings. Canonical JSON and profiles require quoted decimal fractions. A scalar statistic is `sum`, `mean` or `reading`. For `individuals`, supply a nonempty `sample.values` map of member to a single value or a nonempty array of repeat readings. A sum may include a breakdown with one value per member. The breakdown must equal the total. Sample size, distinct member IDs and individual values must agree when provided. `complete=true` asserts coverage of the sampled units, never coverage of the population.

Canonical `members` and keys of `values` denote stable, namespaced IDs unless `identity=round_local` is supplied. Do not promote within-survey numbers to stable identities. Matching a local key across surveys is forbidden. `design` documents the sampling design. No inference about random sampling, representativeness or the population follows from the design label. `origin` traces explicit declarations, field mappings and positional references. The caller owns the truth of these assertions.

Accumulate using exact rationals. Normalize before aggregation. Round only the final numeric display to two decimal places, ties away from zero. Strip trailing zeros except that mm keeps one fractional digit. Keep `basis.exact` as an integer or reduced fraction and flag rounded results, especially nonzero values rounded to zero. Bounds are exact quantities in the canonical unit.

## 4. Selection and ordering

1. Validate the complete snapshot, even when a pair is supplied. Collapse exact retransmissions by reference including normalized member-list order. A conflicting revision under the same reference or reuse of a source reference blocks the decision. A part must refer to a parent, never another part. No implicit latest-revision selection.
2. A comparison requires exactly two parent observations, or `pair` must select two distinct existing parents. Never pick a convenient pair when several are available. Attach the selected parents' parts. Compare by time, independent of selector order.
3. Require matching time precision. Calendar days use the same named zone and different dates. Do not synthesize midnight. Instants must have explicit UTC offsets and differ after normalization. Intervals are positive, half-open and non-overlapping. Different offsets denoting the same instant do not establish order.
4. Match metric, canonical unit, statistic and aggregation entity. Distinguish missing measurements from zero. Check components. For stronger comparisons require matching scope, distinct explicit survey IDs, identical versioned methods, complete samples and known positive cardinalities. Repeated measurements cannot be summed as separate members.

## 5. The eight questions

| Question | Definition |
|---|---|
| `reported_delta` | Later scalar minus earlier scalar. This describes two reports only. Preserve caveats about methods, membership, scope, surveys and unverified weighting. It cannot turn individual lists into a reported mean. |
| `sample_mean_delta` | Subtract equal-entity means. For individual lists average within each entity first. For complete additive totals divide by the valid sample sizes. Composition may differ. |
| `measurement_mean_delta` | Subtract all-reading means from individual lists. Flag `unequal_sampling_frequency` if repetition counts differ within either survey. |
| `baseline_total_delta` | Restrict both totals to **all** earlier members. Require verified inclusion in the later set. Return a number only for a singleton difference range. |
| `common_total_delta` | Restrict both totals to the nonempty intersection. Disclose common count and excluded IDs for both dates. Never silently replace the baseline question. |
| `baseline_direction` | Use the baseline bounds. Return a direction only if every feasible difference has that sign. |
| `sample_rate_delta` | For a metric explicitly marked `period_total: true`, subtract the earlier per-entity daily rate from the later one. Require two complete sums and explicit non-overlapping intervals. |
| `time_mean` | Supply a half-open `window`. Require one metric, time entity, versioned method and scope. Use the sum of interval means times durations divided by the entire window duration. Reject parts, overlap, overhang, missing data and gaps. Return missing intervals in UTC for gaps. No interpolation. |

### Period totals and rates

A profile may declare `period_total: true` for an additive count or amount accumulated during a reporting period. The built-in `harvest_mass@1` does so. A snapshot of visible fruit does not. Do not infer accumulation from the unit or the presence of two timestamps.

For interval comparisons of additive quantities, `basis.duration_days` records both exact elapsed durations in 24-hour days. Normalize endpoints to UTC before subtraction. Include `unequal_durations` when the durations differ. Existing questions keep their meanings and carry `not_a_daily_rate` for these comparisons. In particular `baseline_direction` refers to totals for the baseline members.

For `sample_rate_delta`, divide each total in its canonical unit by its own sample size and elapsed days. Record these exact rates in `basis.rates`, subtract, then round once. This assumes full coverage over each interval and a constant denominator within it. A gap between non-overlapping intervals is allowed. Never fill gaps, infer durations from survey dates, or turn stocks into rates. Changing membership permits a comparison of sample rates only.

### Bounds for additive quantities

A detail row uses `part_of` and a strict nonempty subset of the parent. Match survey, time, scope, identity space, measurement procedure and semantics. For a component and its parent, compare instants and both interval endpoints in UTC at the supplied precision. Calendar days must still agree on date and named zone. Preserve the original source time in the input. Parts must be mutually disjoint and consistent with the parent and any individual breakdown. Never count both the parent and its parts.

For each survey split the total into disjoint known blocks and the residual block. Expand verified individual values into singletons. For a block worth q, its contribution to a selected cohort is [q,q] if contained, [0,0] if disjoint, and [0,q] otherwise. Sum endpoints. The difference between earlier [a,b] and later [c,d] lies in **[c−b,d−a]**. These bounds describe constraints on observations, not confidence intervals.

Include `decreased` if the lower endpoint is negative, `unchanged` if zero is included, and `increased` if the upper endpoint is positive. Return null for more than one possible direction. If direction alone is established, label the magnitude unknown. For example, 112 across 10 continuing subjects and 95 across those 10 plus two others implies [−112,−17]. It proves a decrease without determining its size.

## 6. Results and conformance

The full result includes the question, rules, status, reason, value, unit, evidence, basis, limits and checks. List evidence by observation time for ordered parents, then by reference for their parts. For a time mean list intervals chronologically. Mirror this order in `basis.sources` for answers. Only `answered` carries a value. A direction is an enum with null unit. Holds have null value and unit with a check identifying the missing or disputed field and applicable references. Each check includes a code, field, references and action. An input error requests `correct_input`, selection requests `select_target`, review requests `review_evidence` and insufficient data requests `supply_evidence`. For missing comparison scope, survey, method, sample size or coverage name the affected observations. Include both references for contradictions. A malformed request is `invalid_input`. Unresolved selection is `selection_required`. Incompatible evidence is `review_required`. Absent prerequisites are `insufficient_data`. Follow validation stages in order. Within a combined diagnostic prioritize those statuses in the order just listed. Treat unknown statuses as holds.

Use `run` or library results for conformance. The CLI also offers reference-free summaries for local inspection. Do not treat a summary as a full result. Do not publish raw evidence, mappings or sensitive diagnostics.

[Cases](cases.json) contain synthetic snapshots and complete expected decisions. For each test, combine its `expect` object with the test's `question`, `schema` set to `cetra.kernel.result/1` and the rules identifier at the top of this document. Object key order is immaterial. Match array order, JSON types, all fields and their presence exactly, including nested references, the profile, selected ranges, limitations and hold checks. Use the canonical output even if another representation would be numerically equivalent.

`verify.py --emit-inputs` emits only requests. Submit a JSON array of decisions in the same order to `--answers`. Use `--expanded` on both calls to include every input permutation and duplicate transmission. The verifier checks each full decision against the same fixture and cross-checks the range arithmetic, possible directions and magnitude caveat. It never imports the kernel.

The result schema checks structure and the sign of both bounds for answered directions. The verifier also detects wrong bounds of the same sign, incorrect sources and missing caveats in the examples. Passing these examples only demonstrates agreement on the published inputs. Keep rules, schemas and fixtures pinned together.
