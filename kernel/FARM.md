# 自分の週報と集計関数を点検する

農業向けのローカル試作です。利用者が用意するのは CSV、辞書のリスト、または pandas DataFrame です。1行は1調査または1期間の集計値です。個体別に1行ずつある表を直接読ませると、複数の候補として保留になります。トマト版の訂正履歴処理や [Kernel のリクエスト形式](SPEC.md) とは入力・出力が違います。

[比較条件の診断、期間中の分母変更、農場定義、追跡、過去の再現、検査の拡張](OPERATIONS.md)

## 時刻精度

Excel の日付セルを `pandas.read_excel` で読むと時刻が 00:00 に補われることがあります。調査の `at` が0時ちょうどの場合は、文字列、datetime、DataFrame のいずれも既定でその日全体として扱います。9時の調査と順序が確定しなければ保留します。期間集計の始点と終点には適用しません。

- 0時を実測した行は列 `time_precision`（時刻精度）に `instant` を指定します。時計のない日付には指定できません。時刻不明の行は `day` にできます。0時以外の時刻と `day` の併用はエラーです。
- すべての時刻付き0時を信頼できる表に限り `compare(..., midnight_is_exact=True)` または CLI の `--midnight-is-exact` が使えます。診断と履歴再現でも同じ指定を使います。行ごとの指定が優先されます。
- 順序の定まる日付付き観測には `elapsed_days` と `unrecorded_days` を返します。間に記録のない暦日があれば `calendar_gap` が付きます。毎日の調査を要求したり、空いた日をゼロで補ったりしません。
- pandas と openpyxl がある環境では `python3 scripts/check_spreadsheet.py` で日付セルの読み込みと比較を再現できます。

## 4列のCSVで試す

このファイルのあるディレクトリで実行します。合成データだけで試せます。

```sh
python3 -m cetra_kernel.farm examples/weekly-fruit.csv --farm greenhouse_vegetables --metric visible_fruit --lang ja
python3 -m cetra_kernel.farm examples/weekly-fruit.csv --farm greenhouse_vegetables --metric visible_fruit --summary
```

1号棟では、10株で112果から12株で128果に変わっています。合計は16果増え、1株平均は約0.53果減っています。元の10株で増えたかどうかは分かりません。

- `answered` は定義で求めた比較条件が表で揃っている場合です。個体の同一性や記録の完全性を保証しません。
- `conditional` は作期・数え方・調査番号などの列がない場合です。`assumed` に未確認項目を残します。`--strict` では保留します。
- `hold` では差を返しません。分母不足、条件の不一致や空欄、調査の競合、比較相手の不足などが対象です。`reasons` に理由と項目を返します。

`--summary` は件数、合計と単位あたりの増減が逆になる件数、未確認の項目と保留要因を表示します。1件に理由が複数あればそれぞれ数えます。グループ名や観測値は表示しません。`--json` には各グループ名、期間、丸め前の差 `exact`、比較した両方の値 `basis.rates`、分母、注意事項が含まれます。詳細や入力エラーには元のデータを含むことがあります。入力と出力は手元で取り扱ってください。

利用者のファイルでは例のパスを差し替えます。UTF-8 と CP932 に対応し、`日付,ハウス,調査株数,着果数` や `2026/12/7`、引用符で囲んだ桁区切りの数を読めます。列名が違えば `--column value=果実数` などを指定します。日付・時刻は同じ地域の現地時刻を渡します。CSV のデータ行は1から数えます。

グループごとに調査を時系列に並べ、隣り合う調査だけを比較します。同じ選択項目を持つ再送は1件です。異なる調査の時刻が重なる場合や、同じ調査に複数の異なる記録がある場合は、その区間に関係する比較を保留します。調査番号のない表で異なる時点の数え直しを識別することはできません。

```python
from cetra_kernel.farm import compare, summarize
rows = compare("examples/weekly-fruit.csv", "greenhouse_vegetables", "visible_fruit")
print(summarize(rows))
```

## 日数で答えが変わる収穫量

```sh
python3 -m cetra_kernel.farm examples/harvest-area.csv --farm greenhouse_vegetables --metric harvest --period-end exclusive --strict --lang ja
```

同じ10aで7日間に84 kg、次の10日間に116 kg。期間合計は32 kg増えても、10a・1日あたりは12 kgから11.6 kgへ減ります。この例は面積あたりです。40株あたりの例は [Kernel の日量比較](README.md) にあります。

- 終了日を含む日付は `--period-end inclusive`、終了時点を含まない区間は `--period-end exclusive` を指定します。Python では `period_end="inclusive"` などを渡します。
- 指定がない場合は隣接する境界が同一のときだけ、重ならない半開区間として扱います。境界に空きがあれば保留します。厳密モードでは必ず明示します。別の期間から過去の境界を推測しません。
- 期間の記録が揃っていることは利用者が確認します。頭数・株数・面積が期間内で変わる場合は `--exposures` を使います。時間帯変更がある場合は、オフセット付きの区間を使える Kernel を利用してください。
- 終了コードは保留なしなら 0、保留を含む場合は 1、読み込みや引数のエラーは 2 です。

## 自分の集計関数を検査する

`check` は合成データを渡してローカルで関数を実行します。信頼できる関数だけを指定してください。既定は pandas を使用します。辞書のリストで受け取る場合は `make=list` で追加依存を省けます。

```python
from cetra_kernel.farm import check

def totals(rows):
    return rows[-1]["fruit_count"] - rows[0]["fruit_count"]

for result in check(totals, "greenhouse_vegetables", "visible_fruit", make=list):
    print(result["trap"], result["result"])
```

pytest では、次の例の `weekly_change` を自分の関数に差し替えます。

```python
from cetra_kernel.farm import assert_comparisons

def test_weekly_change():
    assert_comparisons(weekly_change, "greenhouse_vegetables", "visible_fruit",
                       grading="value",
                       columns={"group":"plot", "at":"date", "plants":"plants",
                                "value":"fruit_count", "method":"method",
                                "survey":"survey_id", "cycle":"cycle"})
```

- 既定の `grading="direction"` は向きと保留を検査します。`grading="value"` は差の数値を未丸め値または小数第2位までの表示値と照合します。許容誤差は絶対・相対ともに 1e-12 です。
- 数値、または `change` を持つ1件の辞書か1行の表を返してください。保留は None または欠測値で表します。別形式には `read=` を指定できます。例外はエラーです。保留を表す専用例外は `hold_exceptions=(MyHold,)` と宣言できます。
- 誤答は `misled`、答えられる問いを保留した場合は `missed`、予期しない例外は `error`、列がなく試せない場合は `not_visible` です。`assert_comparisons` はいずれも失敗とします。`allow_not_visible=True` で未検査の項目を除外できますが、全項目未検査では合格しません。

## 対応する草案

| 類型 | 指標 | 比較単位 | 確認する条件 |
|---|---|---|---|
| `paddy` | `yield` | 水分15%換算の kg/10a | 玄米か籾か、品種、水分 |
| `greenhouse_vegetables` | `visible_fruit` | 果/株 | 数え方、作期、調査番号 |
| `greenhouse_vegetables` | `harvest` | kg/10a/日 | 収量区分、作期、期間 |
| `greenhouse_vegetables` | `harvest_per_plant` | kg/株/日 | 収量区分、作期、期間 |
| `orchard` | `fruit_on_tree` | 果/樹 | 摘果前後、数え方、調査番号 |
| `dairy` | `milk` | kg/頭/日 | 出荷量か生産量か、期間 |

面積はアール、重量はキログラムです。水分列がない水稲収量は換算できないため保留します。[各類型の定義](cetra_kernel/farm/types/) は試作です。営農担当者の確認と実際の表での検証が必要です。
