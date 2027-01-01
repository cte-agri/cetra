# Sample history / サンプルの変更履歴

## 0.5.2 · 2027-01-01 JST

Observation Kernel 0.1.0.dev10

- [Farm tables](kernel/OPERATIONS.md) now keep the precision of date-only observations. Re-run same-day comparisons, histories with inclusive end dates and camera counts. A midnight observation defaults to an unknown hour to avoid inferring order after spreadsheet imports. Strict survey counts require a recognized method. Use `greenhouse_camera@1` or `orchard_camera@1` for image-based counts.
- [Harvest review](kernel/FIELD.md) now replans after each decision using the remaining budget. Reports flag calendar gaps and potential decimal-place errors without altering verified totals. Shorter gaps win ties. A supplied cycle must match. Day sheets now show exact signed differences and record acknowledged warnings. Regenerate HTML for sheet v2. Existing v1 JSON still requires an exact source match.
- Use `cetra_kernel.as_result()` for a common read model. The original decision formats are still available.
- 農場表の規則は dev.6、報告の規則は dev.10 です。トマト判定 0.5.0 と汎用 Kernel の規則 dev.3 は維持します。

## 0.5.1 · 2026-12-31 JST

- Repository release with [Observation Kernel 0.1.0.dev8](kernel/README.md). Tomato decisions, schemas, fixtures and the original 0.5.0 sample ZIP are unchanged. The kernel and farm report previews have independent versions.
- The experimental kernel compares equivalent instants, checks bounds and limitations in conformance answers, and supports rate comparisons with explicit exposure. Regenerate preview results and use the bundled fixtures together.
- Added farm profiles, report comparisons and offline [daily checks](kernel/FIELD.md). Reconcile missing weights with verified totals, review repeated surveys, and score outcomes against independent human labels. Count possible gains separately from verified answers.
- 収穫日誌の記入漏れと作業記録を区別し、照合する日を選べる開発版を同梱しました。トマトの判定規則は 0.5.0 を維持します。

## 0.5.0 · 2026-12-31 JST

- Added per-metric `status` and evidence in `fruit.basis` for numeric comparisons. The 0.4.0 values, reasons, notes and checks remain unchanged for the 149 existing fixtures. Switch output schemas together with the implementation. Input schemas are unchanged.
- Added a read-only `audit.py` for strict CSV migration checks, with separate row diagnostics and one decision per plot. The default summary omits IDs.
- 指標ごとの判定分類と着果数の比較根拠、CSV の移行診断を追加しました。0.4.0 の入力を維持し、出力スキーマを更新しました。
- The source archive includes the separate Observation Kernel developer preview (`0.1.0.dev1`). Its contract is independent of the tomato rules in `cetra-samples.zip`.

## 0.4.0 · 2026-12-30 JST

- **Recheck reviewed comparisons.** In 0.3.0 a rejected candidate could change the order of two surveys or displace one of them. Replay the full original input, including rejected records and nearby surveys. Overlapping intervals affecting either of the latest two surveys now hold with `survey_order_uncertain`. Use `survey_at` only when the survey reference times are known. Missing or inconsistent references give `survey_time_conflict`.
- **Migration.** Default `strict` now requires `survey_id` on selected observations. Missing IDs hold with `survey_missing`. Only `compat` can compare by timestamp alone when all IDs are absent. Check `time_only` before interpreting the result.
- `resolution` accepts one review or the history of reviews in the selected series. `fruit.resolution` returns applied choices in survey order. `fruit.ignored_resolutions` identifies earlier surveys skipped as new observations arrive. Unknown surveys and stale active reviews still block comparison. The CSV tool accepts `--resolution` and optional `survey_at` and `members` columns.
- Optional `members` detects a changed fixed sample under a reused set ID. Without lists, the caller must still guarantee set identity. Top-level `as_of` now returns `unsupported_as_of` for both metrics. Supply an upstream snapshot.
- Stem holds now include `evidence` and `checks`. Malformed readings also identify `invalid_fields`. See the [stem input](stem-input.schema.json) and [stem result](stem-result.schema.json) schemas.
- 既定では調査 ID が必要です。過去の採否は履歴のまま渡せます。0.3.0 で採否を指定した比較は、棄却した行と前後の調査を含めて再検証してください。調査の順序や対象を確定できない場合は保留します。基準時刻を推定して補わないでください。従来の結果の再現には [0.3.0 の配布物](https://cetra.nounou.dev/samples/0.3.0/cetra-samples.zip) を使用します。

## 0.3.0 · 2026-12-29 JST

- **Decision change.** Mixed plant sets can now return `series_required`. A valid filter with no matching record returns `series_not_found`. Use `fruit.available_series` to offer a selection. Keep treating unknown reasons as holds. [0.2.0 and its 67 cases](https://cetra.nounou.dev/samples/0.2.0/cetra-samples.zip) remain fixed.
- A human `resolution` can identify the accepted and rejected revisions of a duplicate count. Changing a candidate invalidates a stale decision. No record is overwritten.
- `aggregate` computes monthly stem diameter by measurement or by plant. The browser uses the same JavaScript code. `verify.py --expanded` checks ordering and replay. This version has 85 decision fixtures and 13 separate stem fixtures.
- 系列の選択が必要な場合、指定に一致しない場合、履歴が不足する場合を区別します。重複の採否は調査と版を指定します。茎径は測定単位か株単位かを明示して集計します。以前の判定を再現する場合は、その版の配布物を使ってください。

## 0.2.0 · 2026-12-29 JST

- Strict comparisons now require crop, cycle, method and version. Use `mode: "compat"` only after checking omitted conditions. Results carry rules, mode and optional notes. Keep the original inputs with each decision.
- Added exact series selection, survey identity, UTC microseconds and superseded references. Conflicting older observation revisions no longer block the current revision. Invalid IDs and mixed plots stop that metric. Harvest revisions remain conservative.
- Stable `crop` IDs are separate from translated `crop_name`. The stem diameter example compares two ways of weighting the same plants.
- 判定仕様、入出力スキーマ、第三者向け照合ツールを同梱。既定の判定が厳しくなりました。旧入力を再計算する際は作物・作期・方法・版を補い、必要な場合に限り互換モードを明示します。

## 0.1.0 · 2026-12-29 JST

40 cases, CSV checks and exact millisecond grouping. This version allows symmetric omissions and cannot group by survey. [Original archive](https://cetra.nounou.dev/samples/0.1.0/cetra-samples.zip).

旧版の URL と ZIP は固定です。旧版の結果と新版の結果を同じ判定として混ぜないでください。

## Compatibility / 互換性

Pin the entire versioned directory, including cases. Compare the complete result for that version. During 0.x, changes to default decisions, required fields or reason meanings require a new minor version. Treat unrecognized reasons as a request for review. Do not substitute a numeric zero.

0.x では既定値・必須項目・理由の意味を変える場合にマイナー版を上げます。処理と検証データの版をそろえ、未知の理由は要確認として扱ってください。
