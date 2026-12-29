# Sample history / サンプルの変更履歴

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
