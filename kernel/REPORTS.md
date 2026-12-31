# 報告に書かれた数字の増減を比べる

[作業と収穫量の確認・再測定と別標本の区別・現場での採点](RECORD-CHECKS.md)

[3列の日計・日本語CSVの診断・訂正・拠点配分・現場評価の手順](TRIAL.md)

同じ日に複数の調査結果があるときは、どの報告を選んでも結論が一致するかを調べます。重量明細では単位を kg にそろえます。欠測を含む場合、差が分からなくても方向だけを判断できることがあります。

この処理が扱うのは記録日ごとの報告です。株の成長、収量、農場全体の実績を推定しません。調査株数・面積・対象期間が分かる場合は [農場表の比較](FARM.md) も使えます。

## 合成データで試す

このファイルのある場所で実行します。Python 3.9 以上、追加ライブラリ不要です。

```sh
python3 -m cetra_kernel.farm.reports examples/reported-mass.csv --question mass_direction --joint --bounds --summary
python3 -m cetra_kernel.farm.reports examples/reported-means.csv --question mean_direction --joint
```

最初の例は3組です。1組に回答、1組に仮定付きで回答し、1組は保留します。2番目の例では、最初の組は増減のどちらもあり得るため保留し、次の組は増加と答えます。終了コードは全組回答で 0、保留・条件付き・比較なしで 1、入力エラーで 2 です。両例とも 1 が正常な実行結果です。

- `--summary` では件数・割合・保留理由・限界だけを出力します。理由別の `blockers` は重複あり、組み合わせ別の `hold_combinations` は重複なしです。集計結果も共有前に内容を確認してください。
- `--summary` を外すと記録日、グループ、差の範囲、根拠行 ID などを出します。これらは手元だけで確認してください。
- `--joint` は複数拠点の同じ集合全体を比較する選択です。拠点間に按分しません。拠点別に比べるには配分を指定します。
- `--bounds` は `mass_direction` 専用です。空欄を独立した非負重量の未記入分と仮定できる場合だけ指定します。取消、差引、重複を含む可能性があれば使いません。

## 自分の表を渡す

```python
from cetra_kernel.farm.reports import compare_reports, summarize_reports

report = compare_reports("examples/reported-mass.csv", "mass_delta", joint=True)
print(summarize_reports(report))
```

CSV（UTF-8・Shift_JIS）、辞書のリスト、DataFrame を受け取ります。サンプルの見出しに合わせてください。各行は1件の測定明細または重量明細です。履歴を使う場合は各行に版を付け、同じ定義と同じ対象集合を持つ範囲を選んでから渡します。日時・ID・指標の版は文字列のまま保持してください。複数作物や区分があるときは先に分けます。

| 列 | 役割 |
|---|---|
| `id` | 全行で一意な明細 ID。完全一致する再送は1件と数えます。同じ値でも ID が違えば別の明細です。同じ ID・同じ版に矛盾があれば入力エラーです。 |
| `group` | 対象と条件が固定された系列の識別子。構成拠点や作物が異なる場合は同じ識別子を使い回さないでください。 |
| `scope` | 単一拠点は `single`、複数拠点は `joint`。途中の切替は保留します。 |
| `day` | 業務日を YYYY-MM-DD で指定。記録のある隣接日を比べます。間隔を1日とは仮定しません。 |
| `value`, `unit` | 記録値と単位。空欄は欠測、0 は実測ゼロです。 |
| `assertion`, `lifecycle` | 任意。指定時は `actual_report` または `observation` かつ `active` の行を使用します。計画や撤回済み行などは除外数に含め、未知の分類はエラーです。省略時は呼出側で選別済みとします。 |

### 報告平均の向き `mean_direction`

`metric`、`version`、`mode=reported_mean` を指定します。測定方法 `method`、測定位置 `position` は任意です。両日とも記載がなければその事実を `limits` に残します。片側の欠落や定義・単位の変更、個体値の混入は保留します。

前日の候補が 7 と 9、次の日が 8 と 11 なら、差は最小 −1、最大 +4 です。標本数の不明な平均を再平均せず、どの組でも同じ符号になる場合だけ方向を返します。範囲の両端の間の値がすべて実現可能とは限りません。

### 報告重量の差 `mass_delta` と方向 `mass_direction`

`stage` は測定工程、`role` は明細の役割です。独立した明細 `independent` だけを足します。明細のない記録には専用の1行を置き、`role=unreported`、重量と単位は空欄にします。入力前に欠測行を落とすと、途中の欠測日を飛び越してしまいます。

- 750 kg → 1 t は +250 kg です。換算は g、kg、t のみです。総計と内訳の混在、未対応単位、負数、工程の変更は保留します。全行が工程不明なら `stage_unknown` を残します。
- 1,000 kg → 1,100 kg ＋ 未記入なら、非負加算を仮定した差は +100 kg 以上です。方向だけが `conditional` で、正確な差は空です。次が 1,200 kg なら、未記入分によって前後の大小が変わるため保留です。
- `mass_delta` は欠測があれば必ず保留します。数字のない日の行を消したり、未記入をゼロに変えたりしないでください。

## 結果を使うとき

`status` は `answered`、`conditional`、`hold` です。必ず `limits` と `assumed`、保留なら `reasons` と `next` を一緒に扱います。`value` は方向または正確な重量差、`exact_delta` と `possible_delta` は単位 `delta_unit` の有理数文字列です。上限や下限が分からない場合は `null` です。分数は Python の `Fraction` で読めます。比較組数は各系列の記録日数から1を引いた数の合計です。1日だけの系列は `single_day_series` に数え、割合の分母には入りません。
