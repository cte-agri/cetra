# Cetra

Can you compare two counts of visible fruit? Cetra checks the sampled plants, survey, method and revisions before it reports a change. When the evidence is incomplete it returns `null`, the reason and what to check next.

[Interactive demo](https://cetra.nounou.dev/#demo) · [日本語ガイド](GUIDE.md#日本語) · [Rules](SPEC.md) · [Changelog](CHANGELOG.md) · [Contribute](CONTRIBUTING.md)

> [!IMPORTANT]
> **Recheck results saved with 0.3.0.** In [0.3.0](https://cetra.nounou.dev/samples/0.3.0/cetra-samples.zip) a rejected reading can reverse a comparison if survey intervals overlap. [Recheck earlier results](CHANGELOG.md) before using them.

## New in v0.5.2 · Replan a harvest review

A blank weight can mean that the work was logged separately from the amount. If you can check only two days, which daily totals would unlock the most comparisons? Use the [field guide](kernel/FIELD.md) and the synthetic ledger. No login, upload or Python dependencies are required.

```sh
(cd kernel && python3 -m cetra_kernel.farm.reports examples/replan-days.csv --question mass_delta --field-sheet ../field.html --budget 2)
```

Open `field.html` locally. Mark April 2 as unavailable. With one check left, Cetra suggests April 4. Enter 3 kg to see the +2 kg difference to April 5. Export the result before closing. Report only what you can verify. The sheet and exported decisions contain private record references when run on your data.

The [release](https://github.com/cte-agri/cetra/releases/tag/v0.5.2) includes the independent **Observation Kernel 0.1.0.dev10** preview as a trial ZIP and wheel. The **tomato rules and cetra-samples.zip remain at 0.5.0**. Keep the trial and your real farm data separate.

4月2日の原票が見つからないとき、残り1日でどの日を確認すればよいかを試せます。4月4日に3 kgを記入すると、5日との差は＋2 kgです。[試用手順](kernel/FIELD.md)と[記録の確認・現場での採点](kernel/RECORD-CHECKS.md)を参照してください。

## Check your CSV with the 0.5.0 tomato rules

Run these commands with Python 3.9+ in the repository root or the extracted `cetra-samples.zip`. The audit reads the file locally and leaves it unchanged.

```sh
python3 audit.py observations.csv
python3 audit.py series.csv --plant-set set-1 --details
```

The first command checks how many plots have an answer in strict mode. The second shows the chosen series with local evidence. [Read the migration guide](GUIDE.md#migration-audit). A numeric `fruit.change` now carries `fruit.basis`. Check whether the sample was matched by individual IDs or by group ID and size alone. Render each metric's `status` with its reasons, notes and pending checks. If you validate outputs, update the [decision](result.schema.json) and [stem](stem-result.schema.json) schemas with the code. The 0.4.0 inputs still work.

## Try the same survey two ways

Use Python 3.9 or later from the repository root. The examples use synthetic tomato data and run offline without installing packages.

```sh
python3 check.py observations.csv --plot tomato-a
```

The same group ID and sample size were recorded for 112 visible fruit on December 7 and 128 on December 14. The CSV has no individual IDs, so `fruit.basis.membership` is `plant_set_and_count`. The result cites both records and reports **+16 visible fruit**. These counts alone cannot tell us how many fruit set or were harvested.

The default `strict` mode requires a `survey_id` for every selected observation. A recount five minutes later may still be the same survey. Use `--mode compat` only for legacy records without any survey IDs, and display the `time_only` caveat. Never derive an ID from a row number or a timestamp.

Now use a file containing two sets of plants. The first command deliberately exits with status 1 so you can inspect the available series.

```sh
python3 check.py series.csv --plot tomato-a
python3 check.py series.csv --plot tomato-a --plant-set set-1
python3 check.py series.csv --plot tomato-a --plant-set set-2
```

| Selection | Change | Reason |
|---|---:|---|
| Unspecified | `null` | `series_required` |
| `set-1` | +16 | `comparable` |
| `set-2` | −5 | `comparable` |

To use your own data, keep it outside the repository and follow the [CSV guide](GUIDE.md#csv). The checker reads your local files without sending them to a service. Keep farm records out of issues, commits and pull requests.

## What the rules cover

- [Fruit and harvest](SPEC.md) · `decide` compares two survey groups and separately totals confirmed harvest reports. Corrections supersede earlier revisions. When the order is uncertain, the comparison waits for reliable survey times. [Check duplicate readings](GUIDE.md#review-a-duplicate--同じ調査の重複を確認する) against the exact revisions in the current pair. Pass the review history unchanged as more surveys arrive. `fruit.ignored_resolutions` lists earlier surveys whose choices were not used.
- [Stem diameter](https://cetra.nounou.dev/#stem) · `aggregate` computes a monthly mean per measurement or per plant. In the example both plants grow by 1 mm, yet the mean across readings falls by 2.2 mm. [Run both calculations](GUIDE.md#stem-diameter--茎径).
- [Input](input.schema.json) and [result](result.schema.json) schemas describe `decide`. The [stem input](stem-input.schema.json) and [stem result](stem-result.schema.json) schemas describe `aggregate`. [Decision cases](cases.json) and [stem cases](stem-cases.json) include expected results for independent implementations.

## Observation kernel · development preview

Can you prove a decrease even when the amount is unknown? The [observation kernel](kernel/README.md) answers eight questions about reported values, matched groups, sampling weights and sensor intervals. It has separate input and result schemas. Run it locally with synthetic data. Use the `kernel/` directory in the source archive for this separately versioned preview (`0.1.0.dev10` in this tree). [Check harvest work and repeated surveys](kernel/RECORD-CHECKS.md) before comparing weights or sample means. The smaller `cetra-samples.zip` contains the tomato tools only.

[日本語ガイド](kernel/README.md) · [Kernel specification](kernel/SPEC.md) · [Conformance cases](kernel/cases.json)

## Run the checks

With Python 3.9+ and Node.js 24 installed, run the offline tests. They include seeded comparisons across the three implementations.

```sh
node scripts/generate.mjs --check
python3 scripts/test.py
python3 -m unittest discover -s kernel/tests
```

CI also runs `python3 scripts/check_schemas.py` with the development dependency `jsonschema==4.26.0`. The rules, CSV tool and verifier need no installed packages.

For just one implementation, run `python3 example.py cases.json`, `node example.mjs cases.json` or `node example.mts cases.json`. To test your own implementation without loading the reference code, follow [the verification guide](CONTRIBUTING.md).

## 日本語

0.5.0 では `python3 audit.py observations.csv` で CSV を移行前に検査できます。既定は集計のみです。区画別の根拠は `--details` で確認します。`status` は指標別の回答状態、`fruit.basis` は比較できたときに照合した条件です。0.4.0 の入力はそのまま使えます。結果を検証する場合は、出力スキーマも更新してください。

0.3.0 以前からの移行時は、調査 ID を確認してください。0.3.0 では不採用の観測時刻が比較結果に影響します。調査期間が重なる場合は、元の記録を確認してから再判定してください。

Cetra は、同じ株を同じ条件で調べたかを確かめ、見えている果数の差と根拠を返します。条件が不足していれば比較を保留します。収穫報告は確定分だけを集計します。既定では調査 ID が必要です。過去の採否は履歴に残したまま渡せます。直近の比較に使わなかった調査 ID は `fruit.ignored_resolutions` に返します。

[日本語のデモ](https://cetra.nounou.dev/ja/#demo) と [手元の CSV で試す方法](GUIDE.md) を用意しました。反例は実際の農場データを含まない合成例にして、[投稿手順](CONTRIBUTING.md)をご覧ください。

## Scope and license

This repository starts with the rules, local code, synthetic fixtures and agent skills from the [0.3.0 sample ZIP](https://cetra.nounou.dev/samples/0.3.0/cetra-samples.zip). Repository documentation and test automation are maintained here. Pin a commit and the corresponding rules and test data together for reproducible results.

The sample software, associated documentation, synthetic data, tests and skills are available under the [MIT License](LICENSE). This repository does not grant rights to the NOUNOU, Cetra or CTE names, logos, websites, services or farm data. It contains no hosted service or production credentials.
