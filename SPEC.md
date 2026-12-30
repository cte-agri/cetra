# Cetra tomato comparison 0.5.0

The `decide` function answers two independent questions for one plot. How did the **visible** fruit count change? How many kilograms were confirmed for the supplied reporting period? The caller chooses that period, crop cycle and yield class before sending harvest reports. This sample cannot infer new fruit set, yield, or a historical state at a particular receipt time.

[Input schema](input.schema.json) describes well-formed requests. [Result schema](result.schema.json) describes the full JSON decision. [Cases](cases.json) include deliberately invalid requests. Run every case through the decision function, including inputs rejected by the schema. A fixture with `input_schema_valid: false` deliberately violates the input schema. The schema checks the entire submitted document. The decision function checks survey presence only on current rows in the requested series, so it can still answer if only a superseded or filtered row lacks a survey ID. The rules below also check dates, identity and relationships across rows. [Verify your implementation](CONTRIBUTING.md).

## Outcome classification and evidence

The comparison and aggregation rules retain the 0.4.0 decision criteria. Each metric carries its own required `status`. Never infer success for one metric from the other. Preserve `reason`, `checks`, references, review history and `notes`. Consumers must hold unknown codes for review.

| Status | When it applies |
|---|---|
| `answered` | Numeric fruit change or confirmed kg (including zero), or `aggregated` stem results. A numeric subtotal with `draft_excluded` still excludes pending drafts. |
| `insufficient_data` | `insufficient_history`, `observation_missing`, `conditions_missing`, `survey_missing` or `not_received`. |
| `selection_required` | `series_required`, `series_not_found` or `invalid_weighting`. Choose an explicit series or weighting. |
| `invalid_input` | `invalid_plot`, `invalid_mode`, `invalid_series`, `invalid_observation`, `invalid_report`, `invalid_measurement` or `unsupported_as_of`. |
| `review_required` | All other holds, including a stale review, competing readings, changes in method or plants, uncertain order and drafts with no confirmed subtotal. |

Only an answered fruit comparison includes `fruit.basis`. These are facts about the selected records, not a confidence score or proof of physical identity. Never emit plant IDs here.

- `membership` is `member_ids` for equal explicit ID sets and `plant_set_and_count` when both lists are absent.
- `survey_identity` is `explicit_id` when the surveys have IDs, otherwise `time_only`. The latter is possible only in compat with the same note.
- `temporal_order` is `survey_at` for agreed reference times, `disjoint_intervals` for strictly separated survey windows (including points), or `observation_time` when grouping by time alone.
- `method` is `same_version` if both method and version match, otherwise `assumed`. `assumed_conditions` lists all omitted fields in crop, cycle, method, method_version order. An empty array means none. A nonempty array requires the `conditions_assumed` note.

## Which observations count?

A survey is a counting round. Multiple records may describe the same round. A review records a person's choice among those records. A series identifies the plants and conditions under which the question is asked.

| Situation | What the grower can conclude |
|---|---|
| Two counts five minutes apart without survey IDs | The records could be a recount. Ask which surveys they represent. |
| Two records in S1, one of them accepted, and a later S2 | Compare the accepted S1 record with S2 if both surveys are ordered and comparable. |
| The next survey S3 arrives | Compare S2 with S3. Keep the S1 review in the input history and disclose that it was unused. |
| A selected candidate has been revised | Verify the changed evidence before reusing a decision. |

## 1. Identity and order

- Return `rules` equal to `"0.5.0"`, the effective `mode` (default `strict`, or `compat`, otherwise null), `plot`, `fruit`, `harvest` and `checks`. Echo a valid explicit `series` when mode and plot are valid unless `as_of` is present. After plot validation, any top-level `as_of` (including null) holds both metrics with `unsupported_as_of` and just `provide_snapshot`. Supply the relevant historical snapshot upstream. Never silently interpret the current revisions as a past answer.
- A non-object request or invalid plot produces a null plot and two `invalid_plot` holds. Omitted arrays mean empty. Explicit null or a non-array invalidates that metric. Handle the two metrics separately. Extra display fields such as `crop_name` are ignored. The machine crop is the observation's `crop`.
- A record is identified within (plot, metric) by a case-sensitive string ID and a positive integer revision. Text keys must be nonempty with no surrounding whitespace (ECMAScript trim characters). Never trim or merge IDs. Reject a nested plot different from the request. Report malformed identity fields in sorted, deduplicated `invalid_fields` (row, id, revision or plot). Cite only identifiable mismatched-plot rows at this step. Never invent a record ID.
- Integers must be safe JavaScript integers. Booleans are not numbers. Order raw strings by UTF-16 code units. References are ID followed by @ and the decimal revision. Sort lists of problem references lexically, deduplicate replays. For valid selected records sort by ID then numeric revision within each group.
- Times use four-digit years 1000–9999, real calendar dates, T, 24-hour time with seconds 00–59, optional 1–6 fractional digits and Z or an offset ±00:00 through ±23:59. Compare exact UTC microseconds. Timezone aliases and trailing fractional zeros denote the same instant.

## 2. Observations, in precedence order

1. Reject unknown mode (`invalid_mode`) or invalid selector (`invalid_series`). A selector is a nonempty object of exact metadata fields. Only `crop`, `cycle`, `method` together with `method_version`, and `plant_set` are allowed. Do not apply it to harvest reports.
2. Validate identity for **all** observations. Retain every candidate at the highest revision of each ID and return earlier references in `superseded`. A correction can move a record between series. A lower observation revision never supplies a missing value for the higher one.
3. Validate current timestamps, nonempty supplied conditions, optional survey ID, optional `survey_at` (a timestamp requiring a survey ID), plant set and positive plant count. Invalid rows cause `invalid_observation`. Optional `members` lists the IDs of the fixed sample. Require exactly `plants` distinct valid text IDs, ignoring array order. Collapse identical replays. For a shared current ID and revision compare instant, survey, presence and UTC instant of `survey_at`, crop, cycle, method, version, plant set, plant count, member set (including presence) and fruit count. Differences cause `revision_conflict`. No majority vote. Treat invalid counts as invalid even when repeated.
4. If a selector is given, remove definite mismatches. Hold with `conditions_missing` if any remaining row lacks a selected key. If no current observation matches a valid explicit selector, return `series_not_found`. A single match still proceeds to the history check. Never search backward for a more convenient series.
5. One survey is one field visit or counting round. Two timestamps alone do not establish two surveys. Inspect the remaining rows after revision and series selection.
   - In `strict` (the default), every selected observation needs `survey_id`. In either mode, mixed presence is a hold. Return `survey_missing` with the references lacking an ID in lexical order and `verify_survey`. No observations still means insufficient history. A supplied blank or malformed ID remains an invalid observation.
   - Group by `survey_id`. Only `compat` can compare observations when all IDs are absent. Group those by exact UTC instant and attach `time_only` to any numeric change. No tolerance or calendar-day rule can infer identity. For example, 128 at 10:00 and 131 at 10:05 may be a recount. Without IDs, strict holds and compat reports +3 with that caveat.
   - If any selected row supplies `survey_at`, require it on every selected row. All rows in each survey must name the same UTC reference instant. Otherwise hold with `survey_time_conflict` and cite the missing rows and all rows of inconsistent surveys, in lexical reference order. This is an externally assigned time of the survey, independent of the measurement or review time. Represent each survey as a point at that instant.
   - Otherwise use each survey's closed interval from its earliest to its latest measurement, including all candidates. Never infer the order of overlapping surveys from a rejected reading. Without survey IDs, each instant is a point.
6. Group intervals by their end time. If multiple plant sets remain, require a choice (`series_required`) when there are more than two current rows or just one end bucket. Two individual observations in separate buckets still test for a change of plants in step 9.
   - Inspect the last two distinct end buckets, or the only one. If either contains a non-point interval tied with another survey, or its earliest start is at or before the immediately preceding bucket's end, return `survey_order_uncertain` before applying any review. This also checks the boundary with a third survey. Cite all rows ending **as a survey** at or after the earliest start of the inspected buckets, in lexical reference order. Earlier overlaps cannot change the pair and do not block it.
   - Surveys consisting of points at the same instant share one bucket. Keep all candidates. A review cannot merge different surveys at that instant.
7. Take the latest two distinct buckets, oldest first. Apply an explicit review as specified below. List all remaining candidates in `evidence`. A missing or invalid count field (negative, fractional, nonnumeric or out of range) blocks the pair with `invalid_observation` and those problem references. Report such counts outside the pair in `ignored_invalid`. Other malformed current fields still block the metric. A null count is a valid missing observation.
8. Multiple candidates in either bucket mean `ambiguous_observation`, even with equal counts or only one bucket. Fewer than two singletons mean `insufficient_history`. Next, a null count means `observation_missing`.
9. Require crop, cycle, method and method version. One-sided `members`, an incomplete method/version pair, asymmetric omission, or any omission in strict mode means `conditions_missing`. In compat mode allow symmetric omissions and append `conditions_assumed` to notes on a numeric answer. Then check crop, cycle, method including version, and plant set including size and membership, in that order. Different members yield `plants_changed` even under a reused set ID. Without both lists the caller is responsible for set identity. The first mismatch yields `crop_changed`, `cycle_changed`, `method_changed` or `plants_changed`.
10. Otherwise return `comparable` and the later count minus the earlier count. Every hold returns null change. Preserve a measured zero.

### Choosing a series

For `series_required` use the rows left after filtering. For `series_not_found` use all current rows before filtering. Return their references in lexical order as `fruit.evidence` and the distinct selectors in `fruit.available_series`, even if empty. Sort selectors by the tuple (`plant_set`, `crop`, `cycle`, `method`, `method_version`). Omit unknown fields, including both method fields if either is absent. Use the empty string for omitted fields when sorting. A selector identifies records to inspect. It does not certify that their counts are valid.

### Reviewing a duplicate

An optional top-level `resolution` records a human choice or a nonempty array of choices, at most one per survey. Callers can keep the history with the observations. A review never authenticates the reviewer. Verify authorization and the plot upstream. Determine survey order before using any choice.

1. Identify each review by `survey_id` in the selected history. Unknown or filtered-out IDs, malformed choices and repeated survey IDs return `invalid_resolution`. Do not guess whether unknown surveys were earlier.
2. For a survey **strictly before the selected pair**, check the shape and ownership of the references only. Split each reference at the final `@`. Require distinct record IDs from that survey, each with a canonical positive revision no greater than its current revision. Never reapply an old choice or require the set of candidates to be unchanged outside the pair. List these survey IDs in `fruit.ignored_resolutions` in UTF-16 lexical order. Omit the field if none. This list says nothing about whether the earlier decision is still valid.
3. For the latest two buckets validate the complete current candidates as below, even if the times tie. A review of one survey cannot disambiguate another in the same bucket. Validate the entire request before applying any choice. Invalid reviews return neither applied nor ignored decisions. Echo only applied reviews under `fruit.resolution`, preserving object versus array form, oldest first. Omit `resolution` when all were outside the pair.

For example, review a duplicate in S1 and compare S1 with S2. When S3 arrives, the same request with the new observations compares S2 with S3 and reports `"ignored_resolutions": ["S1"]`. If S2 now needs review, S1 cannot settle it.

- Accept exactly the fields below. Require a nonempty `resolved_by` and the literal reason `duplicate_count`. All identifiers follow section 1.
- Each applied choice must cover one complete bucket among the selected two. It must contain at least two distinct current records with the same explicit survey ID, plant set, plant count, member set including presence, crop, cycle, method and version. Every count must be valid and non-null. Tied distinct surveys cannot be merged.
- `accepted` names one current reference. `rejected` must name each other candidate exactly once. On success retain the original survey time for ordering, compare only the accepted row from that bucket and echo the full decision under `fruit.resolution` with rejected references sorted lexically. Leave other buckets unchanged. Any unresolved conflict still blocks comparison. On a valid partial review retain the review even if the other bucket is ambiguous.
- A supplied null, incomplete, stale or otherwise invalid review returns `invalid_resolution` with all selected references in lexical order. Earlier holds take precedence. Never edit the input or count a review as a harvest confirmation.

```json
{
  "survey_id": "first",
  "accepted": "A@1",
  "rejected": ["C@1"],
  "reason": "duplicate_count",
  "resolved_by": "reviewer"
}
```

## 3. Harvest reports

- Validate all identities, then statuses (draft or confirmed) and numeric kg in [0, 1000000000]. Hold invalid input as `invalid_report`. Contradictory status or weight at the same ID and revision gives `revision_conflict`, including older revisions. A later draft may leave an older confirmation in force. Put offending references in `excluded` and leave `included` empty on errors.
- Count the latest **confirmed** revision of each ID once. Put all other unique valid revisions in `excluded`. Sort each list by ID and numeric revision. Round each report to integer grams by decimal half-up before summing. Reject an aggregate over the same limit, listing all references in lexical order. Return kg, or null if no confirmation exists.
- No rows gives `not_received`. Otherwise choose the first applicable reason. A latest draft for any ID gives `draft_excluded`. Multiple confirmed versions of any ID give `corrected`. An explicitly confirmed total of zero gives `confirmed_zero`. Otherwise use `confirmed`.
- Preserve concurrent facts in `notes` in this order. Add `corrected` when a draft takes precedence over a correction. Add `confirmed_zero` when masked by a draft or correction. Add `rounded_to_zero` if any positive included weight rounds to zero grams. A rounded positive value cannot establish a verified zero.

## 4. Follow-up actions

Append at most one check per metric, observations first. Omit unused optional fields and empty notes. Always return evidence, included, excluded and checks arrays in a full decision. The CSV wrapper omits harvest and its check when no harvest file was given.

| Reason | Check |
|---|---|
| invalid_plot | specify_plot once |
| unsupported_as_of | provide_snapshot once |
| survey_time_conflict / survey_order_uncertain | verify_survey_time |
| series_required / series_not_found / invalid_resolution | select_series / verify_series / review_resolution |
| invalid_mode / invalid_series / survey_missing | verify_mode / verify_series / verify_survey |
| invalid_observation / observation revision_conflict | review_observations |
| insufficient_history / ambiguous_observation / observation_missing | add_observation / verify_observation / check_observation |
| plants_changed | recount_same_plants |
| crop_changed / cycle_changed / method_changed / conditions_missing | verify_crop / verify_cycle / verify_method / verify_conditions |
| invalid_report / harvest revision_conflict | review_harvest_reports |
| not_received / draft_excluded | request_harvest_report / confirm_harvest_report |
| all other reasons | no action |

## 5. Monthly stem diameter

`aggregate` answers a separate question from `decide`. [Input](stem-input.schema.json) and [result](stem-result.schema.json) describe this operation. [Stem fixtures](stem-cases.json) contain `input.observations` and `input.weighting`. Pass a single crop with immutable measurement IDs and months already assigned in one farm time zone. Prepare months before calling the function. Missing months are never generated. The caller must check that expected survey months and plants are present.

1. Require `equal_per_plant` or `per_measurement`, otherwise return `invalid_weighting`. Require a nonempty array. Each measurement needs text `id`, `house`, `cycle`, `plant_id`, `method`, `method_version`, local `month` (YYYY-MM, 1000–9999, 01–12), `unit` equal to `mm` and numeric `stem_diameter` from 0 through 10⁹ inclusive. The ceiling is a numerical guard. Reject the entire request on a bad row (`invalid_measurement`). Ignore extra display fields.
2. Collapse identical replays by ID within the whole call. Different required values for one ID give `measurement_conflict`. Repeated measurements must use distinct IDs. Within each house and cycle require the same method and version (`method_changed`), then identical sets of plant IDs in every represented month (`plants_changed`), even for pooled results.
3. Each hold returns `rules`, `reason`, empty `groups`, `evidence` and `checks` as described below. Success returns `rules`, `reason` equal to `aggregated`, `definition` and `groups`. Use rules 0.5.0. The definition fixes `metric` to `stem_diameter`, `unit` to `mm`, `observation_unit` to `measurement`, `population` to `fixed_sample` and echoes `weighting`.
4. Group by (house, cycle, month), sorted lexically by that tuple. Within each group order by ID. Use sequential binary64 addition starting at zero and divide by the count without rounding. With `per_measurement` average all readings (aggregation_unit = measurement). With `equal_per_plant` average within each plant first, then average the plant means in order of first appearance (aggregation_unit = plant). The first describes a typical reading. The second describes an equally weighted plant in this fixed sample.
5. Each group returns `house`, `cycle`, `month`, `method`, `method_version`, distinct plant count `plants`, measurement count `readings`, `mean_mm` and sorted measurement IDs in `evidence`. Neither estimate corrects for unobserved plants, within-month timing or instrument bias.

### Stem holds in priority order

Return a single check. Sort and deduplicate evidence IDs and field names by UTF-16 code units. Cite only valid IDs. A hold never includes partial averages.

| Reason | Evidence | Check |
|---|---|---|
| `invalid_weighting` | Empty | `select_weighting` |
| `invalid_measurement` | All identifiable malformed rows | `review_measurements` |
| `measurement_conflict` | Every conflicting ID | `review_measurements` |
| `method_changed` | All readings of each affected house and cycle | `verify_method` |
| `plants_changed` | All readings of each affected house and cycle | `verify_plants` |

Only `invalid_measurement` adds `invalid_fields`. Collect every invalid or missing required field, `row` for a non-object, or `observations` for an empty or malformed collection. Never use row indices as identifiers.

## 日本語の実装要点

各指標の `status` は回答あり、データ不足、選択待ち、入力不正、要確認の5種類です。着果差を回答できたときだけ `fruit.basis` に照合した株、調査の識別方法、順序、計数方法、仮定した条件を記録します。

1. 区画と各行の ID・版を検査します。文字列の前後の空白は入力不正です。観測は ID ごとの最新版を選び、同一版で内容が異なれば保留します。古い版は `superseded` に残します。
2. 比較対象を絞る場合は `series` を明示します。訂正を反映した後で絞ります。該当しなければ `series_not_found`、複数の株集合が混在して3件以上または同一時点なら `series_required` と候補一覧を返します。2時点に1件ずつなら株の変更を検査します。収穫は別に集計します。
3. `survey_id` ごとにまとめます。調査の基準時刻 `survey_at` を使う場合は、選択した全行に記録し、同じ調査内で同一時刻にそろえます。未指定なら調査の最初から最後までを扱い、直近2回の順序や選択に影響する重なりや端点の接触で保留します。同一時刻の点観測は候補をまとめます。既定の `strict` は調査 ID が必須です。全件に ID がないときの時刻比較は `compat` に限り、数値に `time_only` を付けます。混在時は両モードで保留します。
4. `resolution` は1件または調査ごとに1件ずつの配列です。直近2回より前の採否は参照先を確認して `ignored_resolutions` に調査 ID を残します。適用する判断は全候補と版が一致する場合だけ有効です。未知の調査や不正な判断では部分適用しません。
5. 任意の `members` に調査株の ID 一覧を指定できます。株数と異なる件数、重複、無効な ID は入力不正、片側だけの一覧は条件不足、入れ替わりは `plants_changed` です。欠測、条件不足、作物、作期、方法と版、調査株と株数の順で確認します。`strict` では条件の両側省略も保留します。`compat` のみ、両側で省略した条件を利用者が確認済みと扱い、数値に `conditions_assumed` を付けます。片側のみの省略は常に保留します。
6. 収穫は ID ごとの最新確定版を1回だけ計上し、報告ごとに g に四捨五入します。下書きの除外、訂正、確定ゼロ、丸めによるゼロを区別して読みます。合計の対象期間は呼び出し側がそろえてください。
7. 茎径は `aggregate` に渡します。棟・作期内で測定方法と版、月ごとの株 ID 集合が一致することを確認します。測定ごとの平均と、各株の月平均に同じ重みを与える平均を使い分けます。月は同一の農場時間帯で事前に付け、欠測をゼロで補いません。
8. `as_of` は未対応のため両指標を保留します。呼び出し側で当時の情報を復元してください。茎径の保留は対象の測定 ID と確認事項を返します。
