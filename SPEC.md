# Cetra tomato comparison 0.3.0

The `decide` function answers two independent questions for one plot. How did the **visible** fruit count change? How many kilograms were confirmed for the supplied reporting period? The caller chooses that period, crop cycle and yield class before sending harvest reports. This sample cannot infer new fruit set, yield, or a historical state at a particular receipt time.

[Input schema](input.schema.json) describes well-formed requests. [Result schema](result.schema.json) describes the full JSON decision. [Cases](cases.json) include deliberately invalid requests. Run every case through the decision function, including inputs rejected by the schema. The rules below also check dates, identity and relationships across rows. [Verify your implementation](CONTRIBUTING.md).

## 1. Identity and order

- Return `rules` equal to `"0.3.0"`, the effective `mode` (default `strict`, or `compat`, otherwise null), `plot`, `fruit`, `harvest` and `checks`. Echo a valid explicit `series` when mode and plot are valid.
- A non-object request or invalid plot produces a null plot and two `invalid_plot` holds. Omitted arrays mean empty. Explicit null or a non-array invalidates that metric. Handle the two metrics separately. Extra display fields such as `crop_name` are ignored. The machine crop is the observation's `crop`.
- A record is identified within (plot, metric) by a case-sensitive string ID and a positive integer revision. Text keys must be nonempty with no surrounding whitespace (ECMAScript trim characters). Never trim or merge IDs. Reject a nested plot different from the request. Report malformed identity fields in sorted, deduplicated `invalid_fields` (row, id, revision or plot). Cite only identifiable mismatched-plot rows at this step. Never invent a record ID.
- Integers must be safe JavaScript integers. Booleans are not numbers. Order raw strings by UTF-16 code units. References are ID followed by @ and the decimal revision. Sort lists of problem references lexically, deduplicate replays. For valid selected records sort by ID then numeric revision within each group.
- Times use four-digit years 1000–9999, real calendar dates, T, 24-hour time with seconds 00–59, optional 1–6 fractional digits and Z or an offset ±00:00 through ±23:59. Compare exact UTC microseconds. Timezone aliases and trailing fractional zeros denote the same instant.

## 2. Observations, in precedence order

1. Reject unknown mode (`invalid_mode`) or invalid selector (`invalid_series`). A selector is a nonempty object of exact metadata fields. Only `crop`, `cycle`, `method` together with `method_version`, and `plant_set` are allowed. Do not apply it to harvest reports.
2. Validate identity for **all** observations. Retain every candidate at the highest revision of each ID and return earlier references in `superseded`. A correction can move a record between series. A lower observation revision never supplies a missing value for the higher one.
3. Validate current timestamps, nonempty supplied conditions, optional survey ID, plant set and positive plant count. Invalid rows cause `invalid_observation`. Collapse identical replays. For a shared current ID and revision compare instant, survey, crop, cycle, method, version, plant set, plant count and fruit count. Differences cause `revision_conflict`. No majority vote. Treat invalid counts as invalid even when repeated.
4. If a selector is given, remove definite mismatches. Hold with `conditions_missing` if any remaining row lacks a selected key. If no current observation matches a valid explicit selector, return `series_not_found`. A single match still proceeds to the history check. Never search backward for a more convenient series.
5. Group the remaining rows by `survey_id`. If only some have it, return `survey_missing` with references to the others. If none have it, group by exact UTC timestamp and mark numeric results with `time_only`. Do not infer survey identity from a tolerance. A survey spanning multiple times is ordered by its latest measurement. Surveys tied at that instant share a bucket.
6. If multiple plant sets remain, require a choice (`series_required`) when there are more than two current rows or just one time bucket. This includes a partial selection spanning several sets. Two individual observations at different times still test for an actual change in sample membership in step 9.
7. Take the latest two distinct buckets, oldest first. Apply an explicit review as specified below. List all remaining candidates in `evidence`. A missing or invalid count field (negative, fractional, nonnumeric or out of range) blocks the pair with `invalid_observation` and those problem references. Report such counts outside the pair in `ignored_invalid`. Other malformed current fields still block the metric. A null count is a valid missing observation.
8. Multiple candidates in either bucket mean `ambiguous_observation`, even with equal counts or only one bucket. Fewer than two singletons mean `insufficient_history`. Next, a null count means `observation_missing`.
9. Require crop, cycle, method and method version. An incomplete method/version pair, asymmetric omission, or any omission in strict mode means `conditions_missing`. In compat mode allow symmetric omissions and append `conditions_assumed` to notes on a numeric answer. Then check crop, cycle, method including version, and plant set including size, in that order. The first mismatch yields `crop_changed`, `cycle_changed`, `method_changed` or `plants_changed`.
10. Otherwise return `comparable` and the later count minus the earlier count. Every hold returns null change. Preserve a measured zero.

### Choosing a series

For `series_required` use the rows left after filtering. For `series_not_found` use all current rows before filtering. Return their references in lexical order as `fruit.evidence` and the distinct selectors in `fruit.available_series`, even if empty. Sort selectors by the tuple (`plant_set`, `crop`, `cycle`, `method`, `method_version`). Omit unknown fields, including both method fields if either is absent. Use the empty string for omitted fields when sorting. A selector identifies records to inspect. It does not certify that their counts are valid.

### Reviewing a duplicate

An optional top-level `resolution` records a human choice. It does not authorize, authenticate or store a review. The caller must verify the reviewer and the plot. Never infer a choice from count, ID order or timestamp proximity.

- Accept exactly the fields below. Require a nonempty `resolved_by` and the literal reason `duplicate_count`. All identifiers follow section 1.
- The choice must cover one complete bucket among the selected two. It must contain at least two distinct current records with the same explicit survey ID, plant set, plant count, crop, cycle, method and version. Every count must be valid and non-null. Tied distinct surveys cannot be merged.
- `accepted` names one current reference. `rejected` must name each other candidate exactly once. On success retain the original survey time for ordering, compare only the accepted row from that bucket and echo the full decision under `fruit.resolution` with rejected references sorted lexically. Leave other buckets unchanged. A second unresolved conflict still blocks comparison.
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

`aggregate` answers a separate question from `decide`. [Stem fixtures](stem-cases.json) contain `input.observations` and `input.weighting`. Pass a single crop with immutable measurement IDs and months already assigned in one farm time zone. Prepare months before calling the function. Missing months are never generated. The caller must check that expected survey months and plants are present.

1. Require `equal_per_plant` or `per_measurement`, otherwise return `invalid_weighting`. Require a nonempty array. Each measurement needs text `id`, `house`, `cycle`, `plant_id`, `method`, `method_version`, local `month` (YYYY-MM, 1000–9999, 01–12), `unit` equal to `mm` and numeric `stem_diameter` from 0 through 10⁹ inclusive. The ceiling is a numerical guard. Reject the entire request on a bad row (`invalid_measurement`). Ignore extra display fields.
2. Collapse identical replays by ID within the whole call. Different required values for one ID give `measurement_conflict`. Repeated measurements must use distinct IDs. Within each house and cycle require the same method and version (`method_changed`), then identical sets of plant IDs in every represented month (`plants_changed`), even for pooled results.
3. Each hold returns only `rules`, `reason` and an empty `groups`. Success returns `rules`, `reason` equal to `aggregated`, `definition` and `groups`. Use rules 0.3.0. The definition fixes `metric` to `stem_diameter`, `unit` to `mm`, `observation_unit` to `measurement`, `population` to `fixed_sample` and echoes `weighting`.
4. Group by (house, cycle, month), sorted lexically by that tuple. Within each group order by ID. Use sequential binary64 addition starting at zero and divide by the count without rounding. With `per_measurement` average all readings (aggregation_unit = measurement). With `equal_per_plant` average within each plant first, then average the plant means in order of first appearance (aggregation_unit = plant). The first describes a typical reading. The second describes an equally weighted plant in this fixed sample.
5. Each group returns `house`, `cycle`, `month`, `method`, `method_version`, distinct plant count `plants`, measurement count `readings`, `mean_mm` and sorted measurement IDs in `evidence`. Neither estimate corrects for unobserved plants, within-month timing or instrument bias.

## 日本語の実装要点

1. 区画と各行の ID・版を検査します。文字列の前後の空白は入力不正です。観測は ID ごとの最新版を選び、同一版で内容が異なれば保留します。古い版は `superseded` に残します。
2. 比較対象を絞る場合は `series` を明示します。訂正を反映した後で絞ります。該当しなければ `series_not_found`、複数の株集合が混在して3件以上または同一時点なら `series_required` と候補一覧を返します。2時点に1件ずつなら株の変更を検査します。収穫は別に集計します。
3. 同じ `survey_id` は時刻がずれても同じ調査です。調査を最後の計測時刻で並べ、同時刻の調査をまとめ、直近の異なる2時点を選びます。同じ調査・条件の全候補について人が採否を指定した場合のみ `resolution` を反映します。古い版への判断は `invalid_resolution` です。未解消の候補が複数あれば保留します。調査 ID の有無が混在したら保留、全件なければ時差を反映したマイクロ秒で比較し、数値には `time_only` が付きます。
4. 欠測、条件不足、作物、作期、方法と版、調査株と株数の順で確認します。`strict` では条件の両側省略も保留します。`compat` のみ、両側で省略した条件を利用者が確認済みと扱い、数値に `conditions_assumed` を付けます。片側のみの省略は常に保留します。
5. 収穫は ID ごとの最新確定版を1回だけ計上し、報告ごとに g に四捨五入します。下書きの除外、訂正、確定ゼロ、丸めによるゼロを区別して読みます。合計の対象期間は呼び出し側がそろえてください。
6. 茎径は `aggregate` に渡します。棟・作期内で測定方法と版、月ごとの株 ID 集合が一致することを確認します。測定ごとの平均と、各株の月平均に同じ重みを与える平均を使い分けます。月は同一の農場時間帯で事前に付け、欠測をゼロで補いません。
