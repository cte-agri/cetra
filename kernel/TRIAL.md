# 農場の表を手元で試す

[日計の確認画面を作る・確認できる日数で優先順位を決める](FIELD.md)

[作業と収穫量の確認・再測定と別標本の区別・現場での採点](RECORD-CHECKS.md)

まず同梱の合成データで、回答・保留とその理由を確認します。続いて自分の表を診断し、必要なら担当者が独立に用意した答えと照合します。Python 3.9 以上で実行でき、通信、アカウント、追加パッケージは不要です。

## 1. 日付・棟・収穫量の3列から始める

このファイルがあるディレクトリで実行します。

```sh
python3 -m cetra_kernel.farm.reports examples/daily-kg.csv --question mass_delta --daily-kg --diagnose
```

[日計の例](examples/daily-kg.csv) は6行です。2棟で比較できる4組のうち2組に回答し、残り2組は保留します。収穫ゼロの前後は計算できます。未記入の日の前後は保留し、その日を飛び越しません。

**`--daily-kg` は、単一の棟ごとに1日1行、重量の単位が kg と確認済みのときだけ使います。** 日付は YYYY-MM-DD、棟名は文字列。空欄は未記入、0 は実測ゼロです。重複日や追加列があれば止めます。記録そのものがない日は推測しません。訂正履歴、複数の明細、単位の混在には次の標準表を使います。

## 2. 自分の表を診断する

UTF-8・Shift_JIS に対応します。ファイルは手元に置いたまま、まず `--diagnose` で確認します。独自の見出しは `--column` で指定します。

```sh
python3 -m cetra_kernel.farm.reports examples/report-ledger.csv --question mass_delta --joint --diagnose
python3 -m cetra_kernel.farm.reports examples/daily-kg.csv --question mass_delta --daily-kg --column group=棟 --column value=収穫量 --diagnose
```

| 診断結果 | 読み方 |
|---|---|
| `missing_columns`, `ambiguous_columns` | 足りない列、対応先が複数ある列。列名を見直すか対応を指定 |
| `blank_cells` | 版や計画の除外前の、入力行全体の空欄数 |
| `current_values` | 最新版の有効な明細を重複整理した後の、実測非ゼロ・実測ゼロ・欠測・不正値の数。対象拠点や調査採否を絞る前の件数 |
| `comparisons` | 実際の比較組数、回答・条件付き回答・保留の件数と割合、理由の内訳 |
| `next` | 理由別の影響組数と確認事項。`only_blocker` はその理由だけで止まった組数。修正後の回答数は再実行して確認 |

通常の比較では `--summary` を付けると、グループ名や測定値を出さずに件数だけを確認できます。詳細には実データや担当者の情報が含まれるので、公開や転送は避けます。通常判定と診断の終了コードは全組回答で 0、保留・条件付き・比較なしで 1、入力の修正が必要なら 2 です。

## 3. 訂正、重複、複数拠点の明細を扱う

[報告の原表](examples/report-ledger.csv) と [拠点別内訳](examples/site-amounts.csv) を使います。最初の2日間は全体で 24 → 27 kg、A 棟で 17 → 15 kg です。全体の増加を各棟に当てはめると、A 棟は逆向きになります。

```sh
python3 -m cetra_kernel.farm.reports examples/report-ledger.csv --question mass_delta --joint
python3 -m cetra_kernel.farm.reports examples/report-ledger.csv --question mass_delta --site A --allocations examples/site-amounts.csv
```

- 1つの認可された範囲のデータを渡します。`id` は明細 ID、`revision` は完全な置換を表す正の整数です。最新版を先に選ぶので、撤回された値が旧版から復活することはありません。同一版の矛盾は入力エラーです。
- `state` は `measured`、`zero`、`missing` のいずれかです。省略時は値の有無で区別します。明示した `zero` には値 0、`missing` には空欄が必要です。欠測理由 `missing_reason` は測定値と両立しません。
- 同一 ID・版・内容の再送は1件です。別明細の重複が確認できたら `duplicate_of` に `h1@2` のように元明細と版を指定します。同量でも別 ID の行を自動的に落としません。元明細の更新や内容の違いは再確認が必要です。
- `scope=joint` の対象拠点は `sites` に `A|B` と列挙します。`--site A` では、配分表の `ref,site,unit,value` が全拠点で各1行、非負の換算合計が元明細と一致した場合に使います。ゼロの配分も明記します。配分なしは保留、不完全な配分や古い版は入力エラーです。均等配分や残額からの推定はしません。指定拠点が直接記録された行と複数拠点からの配分が同日に重なる場合も保留します。
- 重複元、配分、調査の採否を参照するときは原表の `revision` を省略できません。時点別の再現には先に [履歴の処理](OPERATIONS.md) を行います。

## 4. 同じ日に複数の平均値があるとき

[同じ表](examples/survey-samples.csv) で問いを変えた例です。

```sh
python3 -m cetra_kernel.farm.reports examples/survey-samples.csv --question mean_direction
python3 -m cetra_kernel.farm.reports examples/survey-samples.csv --question pooled_mean_direction
python3 -m cetra_kernel.farm.reports examples/survey-samples.csv --question mean_direction --selections examples/survey-choices.json
```

| 問い | 例の答え |
|---|---|
| どの報告を比べても方向は同じか | 保留。前回の候補が 8 と 12、今回が 9 と 13 |
| 各日の対象を合わせた標本平均はどう変わったか | 11.6 → 9.4 mm。各報告の平均に標本数を掛け、総標本数で割った結果 |
| 担当者の選んだ朝の調査はどう変わったか | 8 → 9 mm。採用・除外した版を残す |

標本をまとめる問いには各平均の正の整数 `sample_count` が必要です。同日に複数行があれば全行で `disjoint=yes` が必要です。これは「各標本は一度しか入っていない」と入力者が確認した宣言です。標本数や非重複を推測しません。標本平均の変化だけから同じ株の成長は断定できません。

[採否ファイル](examples/survey-choices.json) では採用1件、残り全候補、担当者、理由を指定します。同一対象・日・指標の候補に限ります。単位や方法が違う場合、版の変更や候補追加があった場合は採否を見直します。

## 5. 現場の答えと照合する

計算結果を表示する前に、手元の原表を見て答え合わせ用ファイルを作ります。共有可能な場所には置かないでください。作成時には既存ファイルを上書きしません。

```sh
python3 -m cetra_kernel.farm.reports examples/daily-kg.csv --question mass_delta --daily-kg --review-template labels.json
```

担当者は各ケースの `expected`、`value`、`reviewer`、`reviewed_at`、`reason` だけを記入します。次は、最初の日計が14 kgから0 kgになった組の記入例です。

```json
{
  "expected": "answered",
  "value": "-14",
  "reviewer": "reviewer-1",
  "reviewed_at": "2026-08-05T10:00:00+09:00",
  "reason": "両日の記録を確認。後日は実測ゼロ。"
}
```

方向は `increased`、`unchanged`、`decreased` のいずれかです。重量差は kg の文字列で小数・分数も使えます。保留が正しい場合は `expected` を `hold`、`value` は `null`。非負加算の仮定が必要な重量方向だけ `conditional` が使えます。未確認の組は5項目すべてを `null` のまま残します。

```sh
python3 -m cetra_kernel.farm.reports examples/daily-kg.csv --question mass_delta --daily-kg --score labels.json --summary
python3 -m cetra_kernel.farm.reports examples/daily-kg.csv --question mass_delta --daily-kg --carry labels.json --review-template next-labels.json
```

採点は確認済みの組だけを分母にします。未確認しかなければ誤判定率は `null` です。誤答は根拠のない回答、過剰保留、値・方向の違い、条件付きと断定の違いに分けます。採点時の終了コードは全件記入・一致で 0、未確認または不一致ありで 1、重複採点や古い参照などは 2 です。

データを更新したら `--carry` で新しいファイルに未変更の評価だけを引き継ぎます。比較対象の入力と問いを照合するため、内容・版・採否が変わった組は空欄に戻ります。表示用の担当者識別子は署名や権限証明を兼ねません。元表と評価ファイルの管理は利用者側で行ってください。
