# Cetra Observation Kernel

[日計の確認画面を作る・確認できる日数で優先順位を決める](FIELD.md)

[作業と収穫量の確認・再測定と別標本の区別・現場での採点](RECORD-CHECKS.md)

**開発版 / Developer preview 0.1.0.dev10**　同じ記録でも、報告値の差、同じ個体の変化、増減の方向はそれぞれ必要な根拠が違います。問いを指定すると、計算できる値、言える範囲、保留した理由を返します。

[3列の日計から試す・訂正と配分・現場の正解で採点](TRIAL.md)

[判定仕様 / Specification](SPEC.md) ・ [入力](schemas/cetra-kernel/request.schema.json) ・ [結果](schemas/cetra-kernel/result.schema.json) ・ [適合例](cases.json)

このディレクトリだけで実行できます。Python 3.9 以上と OS のタイムゾーン情報を使用します。通常の実行に追加ライブラリ・ネットワーク・アカウントは不要です。既存のトマト比較サンプルと異なる名前空間・規則版を使います。

親の合計と内訳の時刻は、同じ瞬間なら `09:00:00+09:00` と `00:00:00.000Z` を同じと扱います。区間は両端の一致が必要です。日単位の記録は日付とタイムゾーン名を照合します。dev1 で時刻表記の違いから `invalid_component` になった記録は、元の入力で再検証してください。

[複数の報告平均と重量明細の比較](REPORTS.md) ・ [農場ごとの条件診断・延べ分母・追跡・履歴・関数検査](OPERATIONS.md)

## この開発版の互換性

| 対象 | 版 | 再確認する入力 |
|---|---|---|
| トマトの判定 | 0.5.0 | 判定に変更なし |
| JSON の Observation Kernel | `cetra.kernel/0.1.0-dev.3` | 判定に変更なし |
| 農場の表 | `cetra.farm/0.1.0-dev.6` | 時刻不明・午前0時の調査、終了日を含む集計、施設野菜と果樹の数え方 |
| 報告の比較 | `cetra.reports/0.1.0-dev.10` | 作期が不一致の重量明細は保留。記録間隔、重量の桁、作業日のゼロに注意 |
| 日計の確認票 | `cetra.harvest-day/2` | 同じ原票・版の v1 JSON を読み込めます。HTML は再生成してください |

パッケージの開発版番号と、各処理が返す `rules` は別に管理しています。記録の修正前後を比較する場合は入力と判定版を対で保存してください。

[カメラ観測の設定](OPERATIONS.md#3-農場定義と個体追跡) で確認した条件と未確認の条件を分けて表示します。[収穫日誌の確認票](FIELD.md) は、原票が見つからなかったときも、残りの確認日数に合わせて次の候補を更新します。

[4列の週報を試す・自分の集計関数を検査する](FARM.md)

農場表の dev.6 では、時刻不明の調査と同日の別調査の比較を保留します。表計算ソフトが補った0時も時刻不明として扱います。実測の0時は [時刻精度](FARM.md) を指定します。年産だけの観測は年で出力します。年だけの入力は年産対応の指標に限定します。終了日を含む集計の履歴は、翌日午前0時より前の観測時刻を受け付けません。該当する表は元の記録から再計算してください。

## 三つの判定を同じ形で読む

`decide(request)`、農場表の `compare(...)` の各要素、日誌の `compare_reports(...)["results"]` の各要素に `as_result` を使えます。元の判定と入力は変更しません。

```python
import json
from pathlib import Path
from cetra_kernel import as_result, decide

request = json.loads(Path("examples/direction-request.json").read_text())
view = as_result(decide(request))
assert view["value"] == "decreased"
assert view["possible_delta"]["max"] == "-17"
```

- `cetra.result/1` の `status` は `answered`、`conditional`、`hold` のいずれかです。条件付きの値を使う場合は `assumed` も読みます。Kernel の4種類の保留は `hold` にまとめ、元の分類と版は `source_status` と `rules` に残します。未知の状態はエラーです。
- `value` は正確な数値の文字列（例 `"-8/15"`）、方向、または保留の `null` です。方向には単位を付けません。方向だけが判明した場合は `possible_delta` と `limits` を確認します。
- `reasons` はコード一覧、`checks` は確認内容です。元の形式固有の根拠は `basis`、対象期間・確認範囲・不使用列などは `context` に残ります。明細の版を引用できる場合は `evidence` に格納します。農場表には明細 ID がないため空配列です。詳細には確認者や原票情報を含む場合があります。
- 入力の解釈や履歴の再現は各入口が担当します。時間の前後・区間の重なり・記録間隔は `ordering.py` で扱います。JSON Kernel の時刻精度混在は従来どおり保留します。農場表はローカル日付を時間幅として扱い、順序が定まる別日の観測を比較できます。

## 同じ40株で収穫量が増えたとき

7日で84 kg、次は10日で116 kg。期間合計は +32 kg、1株あたりの期間合計は +0.8 kg です。1株1日あたりで見ると 0.30 kg から 0.29 kg へ **0.01 kg 減少** しています。

```sh
python3 -m cetra_kernel inspect examples/harvest-periods.json
python3 -m cetra_kernel evaluate examples/harvest-periods.json sample_rate_delta --details
```

`basis.duration_days` で期間を、`basis.rates` で丸める前の1日あたりの量を確認できます。各期間に対象数が一定で、収穫記録が期間全体を網羅している場合に使ってください。画面や AI には問い・単位・注意事項も渡してください。

## 1. まず合成データで試す

以下はこの README のあるディレクトリで実行します。

```sh
python3 -m cetra_kernel inspect examples/decline.json
python3 -m cetra_kernel evaluate examples/decline.json baseline_direction --details
python3 -m cetra_kernel run examples/direction-request.json
```

前回の10株に112果。今回はその10株と追加の2株で95果。区画・作期・計数方法が一致し、重複のない非負の個数です。

| 問い | 結果 | 根拠 |
|---|---|---|
| 記録合計の差 | −17果 | 95 − 112。調査株数が異なる |
| 前回の10株だけの変化量 | 保留 | 追加2株の内訳が不明 |
| 前回の10株だけの増減方向 | 減少 | 今回の元の10株は最大95果。差は−112〜−17果 |

今回の合計が112果なら「変化なし」もあり得ます。128果なら増加も減少もあり得ます。前回の10株がすべて含まれるか分からなければ、同じ推論はできません。返す範囲は記録から成立する上下限です。測定誤差や信頼区間は扱いません。

## 2. Python から使う

```python
import cetra_kernel as cetra

rows = cetra.read("examples/counts.csv", "examples/counts.map.json")
for result in cetra.inspect(rows):
    print(result["question"], result["status"], result["value"], result["unit"])

answer = cetra.evaluate(rows, "baseline_total_delta")
print(answer["basis"], answer["limits"], answer["evidence"])
```

この例は今回の合計が128果で、追加2株が30果です。合計差は＋16果、調査株の平均差は約−0.53果/株、元の10株の差は−14果です。内訳を新しい調査として足しません。

| 問い | 何を対象にするか |
|---|---|
| `reported_delta` | 報告の数値だけを比較。帳票上の平均差を同じ個体の生育に読み替えない |
| `sample_mean_delta` | 各個体の反復測定を先に平均し、各個体を同じ重みにする。完全な合計と有効標本数からも計算可能 |
| `measurement_mean_delta` | 測定1回を同じ重みにする。個体による測定回数の偏りを注記 |
| `baseline_total_delta` | 前回の全個体に限定した合計の差 |
| `common_total_delta` | 両回に共通する個体に限定した合計の差。対象数と除外個体を表示 |
| `baseline_direction` | 前回の全個体の合計が増加・不変・減少のどれか一つに決まるか |
| `sample_rate_delta` | 期間合計を各回の対象数と経過日数で割ってから差を取る。1日は24時間 |
| `time_mean` | 欠測も重複もない区間平均を、継続時間で加重した値 |

`inspect` は該当しそうな問いを列挙します。個別指定には `inspect(rows, questions=["reported_delta"])` を使います。3件以上の親記録から比較する2件を選ぶ場合は `pair=["ref1", "ref2"]` または CLI の `--pair ref1 ref2` を使います。先後は観測時点で決めます。

## 3. 自分の記録を対応づける

```sh
python3 -m cetra_kernel inspect examples/weekly.csv --map examples/weekly.map.json
python3 -m cetra_kernel inspect examples/service.json --map examples/service.map.json
python3 -m cetra_kernel inspect examples/frequency.json --details
python3 -m cetra_kernel evaluate examples/unequal_duration.json time_mean --window 2026-06-01T00:00:00+09:00 2026-06-01T04:00:00+09:00
```

[日本語の CSV](examples/weekly.csv) は mm、[JSON](examples/service.json) は cm で逆順です。どちらも報告平均は＋1.0 mm。個体値がないため株別の再集計は保留します。ファイル名や列名から指標の意味を推定しません。

- [CSV対応表](examples/weekly.map.json) の `fields` は左が共通項目、右が元の列名です。UTF-8 の CSV は BOM 付きでも読めます。[JSON対応表](examples/service.map.json) では `items` で配列を、`stat.cm` などで項目を指定します。
- `constants` には帳票や手順書で確認済みの項目だけを指定します。変換の意味を変えたら `id` の版を更新します。値の空欄には `missing_reason` を対応づけます。0は有効な値です。
- 出典の `ref` は項目と版を一意に特定します。出典列がない通常の表形式では、取込元の固定版を `snapshot` に指定できます。差し替え時には必ず版を更新します。行位置を調査IDや個体IDとして使いません。
- `sample.complete` は「今回の標本を漏れなく集計した」という宣言です。区画の全数調査を意味しません。調査回内だけの標本番号なら `sample.identity` を `round_local` にします。

## 4. 新しい対象を追加する

[粘着トラップの CSV](examples/traps.csv) は1行1測定です。[対応表](examples/traps.map.json) と [指標定義](examples/traps.profiles.json) を分けます。

```sh
python3 -m cetra_kernel inspect examples/traps.csv --map examples/traps.map.json --profiles examples/traps.profiles.json --details
python3 -m cetra_kernel run examples/trap-request.json
```

今回の3枚のうち前回と同じ2枚では30匹から24匹、変化は−6匹です。新規に飛来した数は分かりません。別の指標を試す場合は測定単位、合計可能性、対象、比較に必要な範囲を宣言します。例えば同じ「匹」でも累積付着数と新規捕獲数は別の指標です。

`layout=readings` では測定行の `ref`、出力する調査記録の `group`、調査回 `survey`、対象 `member` を明示します。初期設定は回内番号です。別の回との照合には台帳で同一性が保証された `stable` を指定します。個体・測定が欠けた行を自動で間引きません。

## 5. 結果を使う

`status` が `answered` のときだけ値を使います。`value` は数値文字列または方向を示す列挙値です。保留は null です。結果をAIや画面に渡すときは、問い・根拠・限界・次の確認を一緒に渡してください。

保留時は `checks` を順に確認します。`action` は入力を直す `correct_input`、対象を選ぶ `select_target`、根拠を照合する `review_evidence`、不足を補う `supply_evidence` のいずれかです。`field` と `refs` で確認先を絞れます。例えば今回の調査だけ種名を欠く場合は今回の参照と `scope.species` が返ります。

通常 CLI は参照を省いた要約です。`--details`、`run`、Python の戻り値には原記録のIDや条件が含まれます。手元で扱い、公開の反例には合成データを使います。入力の不正で終了コード2、保留を含む通常判定は0です。

入力は許可された一つの時点のスナップショットに限ります。訂正・撤回・同意と権限・組織間の隔離・過去時点の復元は提供元の責任です。複数の版をそのまま入力したり、異なる農場の同名IDを同一と見なしたりしないでください。画像の再推論、予測、母集団や原因の推定は含みません。

## 6. 試験と他言語からの利用

```sh
python3 -m unittest discover -s tests -v
python3 verify.py --expanded --emit-inputs > inputs.json
# 自分の実装で各入力を判定し、同じ順の JSON 配列を answers.json に保存
python3 verify.py --expanded --answers answers.json
```

[検査器](verify.py) は参照実装を読み込まず、44 件の期待結果を全項目で照合します。`--expanded` は順序変更・再送を含む 304 通りです。JSON オブジェクトのキー順は自由です。配列の順序、数値と文字列の区別、根拠、注意事項、確認対象も検査します。例えば、減少と答えていても、根拠の範囲が 1〜2 果なら不合格です。

上の入力出力は同じ開発版で揃えてください。開発用のスキーマ検査は `jsonschema` を使い、`python3 scripts/check_schemas.py` で実行できます。全項目の照合には検査器も必要です。独立実装や実サービスでの検証は別途必要です。
