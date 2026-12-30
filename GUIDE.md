# Cetra 0.5.0 · Tomato sample / トマトの観測と収穫

## 日本語

リポジトリのルートまたは ZIP を展開したフォルダで実行します。Python 3.9 以上、追加ライブラリ・ログイン・通信は不要です。

```sh
python3 check.py observations.csv --plot tomato-a
python3 check.py observations.csv --plot tomato-a --harvest harvest.csv
python3 example.py cases.json
```

1. 初期の2件は株集合 ID と株数（10株）が一致し、112果と128果です。個体 ID は記録されていません。見えている果数の差は＋16です。収量や新たな着果は推定しません。
2. コピーした CSV の最後の行で `plant_set` を変更すると差は `null`。元の CSV に戻し、12月7日の行を別 ID でもう1件追加すると `ambiguous_observation`。該当する記録を確認してください。
3. 収穫 CSV の30 kg は下書きなので未確定です。確認済みの例を試すにはコピー上で `status` を `confirmed` に変えます。元データを変更する機能はありません。
4. 自分の CSV は UTF-8（BOM 可）・カンマ区切りで、下表の列を用意します。列名が違う場合は `--map id=記録番号 --map at=観測日時` のように指定してください。指定区画は完全一致で選びます。

**0.3.0 で採否を指定した場合**　調査が重なると不採用の行の時刻で比較順が逆転する場合があります。不採用の行と前後の調査を含めて再計算してください。詳しくは [変更履歴](CHANGELOG.md) を参照してください。

**旧版を保存している方へ**　検証データが18件の版では、同時刻に複数の観測があると入力順で増減が逆転する場合があります。収穫量の端数処理も修正しました。保存済みのファイルは自動更新されません。この版を別のフォルダに用意し、元の観測と収穫報告を含む入力 JSON を `previous.json` としてそこにコピーして、`python3 example.py previous.json` で再計算してください。`ambiguous_observation` が返ったら、根拠にある記録を確認するまで増減の判断を保留します。

既定の `strict` は調査 ID、作物・作期・方法・方法の版を確認します。複数の株集合が同時に届く場合は `--plant-set set-1` で観測の対象を指定できます。収穫は区画全体のままです。旧ファイルで4列の一部がない場合、条件が一致することを確認してから `--mode compat` を指定します。列を省略する場合と空欄は区別します。ID の前後に空白を入れないでください。

## English

Run the commands above from the repository root or the extracted ZIP folder with Python 3.9+. No account, network or additional packages are required. A change of +16 describes visible fruit for a matching plant set ID and count. This example lacks individual plant IDs. It does not measure new fruit set or yield. Try changing the second plant set or adding another ID at the first instant. Both changes should hold the comparison. The sample harvest is a draft. To try a confirmed report, edit a copy. Use UTF-8 CSV and the exact plot ID. Map local headers with `--map id=record_number --map at=timestamp`.

**Reviews saved with 0.3.0** — A rejected reading could reverse the order of overlapping surveys. Replay all candidates, including rejected readings and adjacent surveys. See the [changelog](CHANGELOG.md).

**Rechecking earlier results** — In the version with 18 cases, input order could reverse the sign of a change when observations shared a timestamp. Version 0.1.0 also corrects rounding for harvest weights. Saved copies do not update automatically. Use this version in a separate folder, copy your original observations and harvest reports there as a single input file named `previous.json`, and run `python3 example.py previous.json`. If you see `ambiguous_observation`, check the cited records before reporting a change.

Strict mode requires survey IDs on the selected observations. Append `--plant-set set-1` to select a series after corrections. This only filters observations. Append `--mode compat` for omitted metadata columns only after verifying that the conditions match. Blank cells in supplied metadata columns are invalid. Remove surrounding whitespace from IDs at the source.

## Series selection / 株集合を指定する

```sh
python3 check.py series.csv --plot tomato-a
python3 check.py series.csv --plot tomato-a --plant-set set-1
python3 check.py series.csv --plot tomato-a --plant-set set-2
```

Both sets were counted in the same surveys. Without a selector, `series_required` lists the options in `fruit.available_series` (exit 1). With a selector the results are +16 and −5.

同じ2回の調査で2組の株を数えた例です。1行目は`series_required` で保留し、`fruit.available_series` に候補を返します（終了値1）。2行目は＋16果、3行目は−5果です。異なる株集合の合計は足し合わせません。

## Migration audit

Run `python3 audit.py observations.csv` from the repository root or extracted ZIP with Python 3.9+. The file stays local. The command writes a JSON report to stdout. It never edits records, invents IDs, infers a survey from a date, switches to compat or accepts a duplicate for you.

```sh
python3 audit.py observations.csv
python3 audit.py series.csv
python3 audit.py series.csv --plot tomato-a --plant-set set-1 --details
```

The first file has two rows and one answered plot, with only `plant_set_and_count` checked. The second command holds one plot with `series_required` (exit 1). The third makes an explicit selection and returns one answer. For a renamed column use `--map survey_id=調査番号`. Repeated mappings may refer to distinct observation columns.

- `input_rows` counts source rows after any plot filter, before revisions or series selection. `rows_missing` counts absent columns and empty cells per field. `rows_invalid` counts CSV conversion errors per field. The same row can appear under several fields. A blank fruit count is a valid missing value. `members` is optional. Its absence alone never causes a hold.
- `plots` counts distinct plots. Each contributes one latest-pair decision in `strict` with no human reviews. `answered + held = plots`. Use `by_status` and `by_reason` for the breakdown. For coverage divide `answered` by `plots`. Do not divide by source rows. This measures readiness for this particular query. It does not measure every historical pair or other farms.
- `answered_membership` splits answers by identity evidence. A matching group and count cannot establish that every individual plant is the same. `--details` exposes local plot and record IDs and line numbers for CSV errors. Keep this output private.
- A missing required CSV header (`missing_columns`) or bad cell (`invalid_csv`) blocks the affected plot. Omit the survey ID column on legacy files to observe `survey_missing`. An empty cell in a supplied ID column fails CSV validation. If row boundaries or plot identity are unknown, the audit stops. No bad row is dropped to obtain a comparison. The report covers observation CSVs only.
- Exit 0 means all plots answered, 1 means at least one hold, 2 means a file, argument or input error. A completed multi-plot report with invalid plots still includes other results.

### CSV 移行前の診断

リポジトリのルートまたは ZIP の展開先で上記コマンドを実行します。`observations.csv` は入力2行、1区画で回答あり。`series.csv` は1区画で系列指定待ちです。最後のコマンドは `set-1` だけを指定します。アカウント・通信・追加依存は不要です。

欠落と変換エラーは列ごとに入力行を数えます。同じ行で複数の問題があり得ます。訂正・再送を含む元の行数と、直近2回を判定した区画数は区別します。`--plant-set` は版を解決した後の判定だけに適用します。`--details` は区画・記録 ID を含むため外部共有に注意してください。

`answered / plots` が今回の入力で数値を返せた区画の割合です。個体 ID の一致まで確認できた区画数は `answered_membership.member_ids`、株集合 ID と株数のみなら `plant_set_and_count` です。調査 ID の未記録や調査順の重なりは原記録で確認してください。全件を互換モードに切り替えたり、時刻から調査 ID を生成したりしません。終了値は全区画で回答ありなら0、保留ありなら1、入力不正があれば2です。

## CSV

| File | Required columns / 必須列 | Meaning / 意味 |
|---|---|---|
| Both | plot, id, revision | Plot and record IDs, positive integer revision / 区画・記録ID、1以上の整数版 |
| observations.csv | crop, cycle, at | Crop and crop cycle IDs, timestamp with Z or ±HH:MM, 0–6 fractional digits / 作物・作期ID、時差付き日時（マイクロ秒まで） |
| observations.csv | method, method_version, plant_set, plants | Counting method and version, stable plant set ID and positive count / 計測方法・版、株集合のIDと株数 |
| observations.csv | survey_id (strict / 既定で必須) | One ID per survey, shared by recounts / 数え直しには同じ調査 ID を使います |
| observations.csv | survey_at (optional / 任意) | One reference instant per survey. Requires survey_id / 全行に指定し同じ調査の基準時刻を統一 |
| observations.csv | members (optional / 任意) | JSON array of distinct plant IDs, one per plant / 株 ID の配列。CSV のセル例 `"[""P"",""Q""]"` |
| observations.csv | fruit_count | Nonnegative integer, empty means missing / 0以上の整数、空は欠測 |
| harvest.csv | status, kg | draft or confirmed, decimal kg with up to 3 fractional digits / 下書きまたは確定、kg は小数3桁まで |

Use a single harvest operation or preselect one period, crop cycle and yield class. All selected reports are included in the review. The sample cannot infer which events belong together. CSV rejects sub-gram precision. The JSON example rounds each kg value to grams using decimal half-up. Both limit the total to 1,000,000,000 kg.

収穫は同じ対象作業か、同一期間・作期・収量区分に絞ってから渡してください。期間は自動判定しません。CSV はグラム未満を拒否し、JSON 例では報告ごとに十進でグラムに四捨五入します。合計上限は10億 kg です。

## Results / 判定結果

- Exit 0 — numeric answer / 指定した指標で値あり
- Exit 1 — held / 比較保留、または指定した収穫に確定報告なし
- Exit 2 — invalid input / 入力不正。行番号と列名があるときはその箇所を確認してください。

`fruit.evidence`, `harvest.included` and `harvest.excluded` identify records by ID@revision within the respective plot and record type. The two latest survey groups must each have one current observation. A newer draft leaves the latest confirmation in force. `checks` lists follow-up actions.

根拠は対象区画の種別ごとの ID@版 です。訂正反映後の直近2調査で観測が一意なときに比較します。後続の下書きは直前の確定版を消しません。`checks` は次の確認事項です。

## Reason codes / 理由コード

| Code | Meaning / 確認すること |
|---|---|
| comparable | Visible fruit counts on the same plants / 同じ株で見えた果数の差 |
| ambiguous_observation | Verify candidates for one survey or instant / 同一調査・同時刻の候補を照合 |
| insufficient_history, observation_missing | Add an observation or check a missing count / 観測時点の不足、欠測 |
| series_required | Choose an entry from available_series / 株集合を選択 |
| series_not_found | Check the selector against current records / 訂正後の系列名を確認 |
| survey_missing | Verify which rows belong to each survey / 判定対象の調査 ID を確認 |
| survey_order_uncertain | Verify overlapping survey intervals before comparing / 調査期間が重なり、順序か対象を確定できません |
| survey_time_conflict | Check all survey reference times / 基準時刻の欠落・不一致を確認 |
| unsupported_as_of | Supply the records known at that time without `as_of` / 当時の情報だけを用意。時点指定は未対応 |
| invalid_resolution | Recheck the survey, reviewer and every candidate revision / 調査と判断者、全候補の版を再確認 |
| plants_changed | Check plant membership and count / 株の集合・株数の違い |
| crop_changed, cycle_changed | Check crop and growing cycle / 作物・作期の違い |
| method_changed, conditions_missing | Check method, version and missing metadata / 方法と版の違い、条件不足 |
| revision_conflict | Resolve incompatible rows at the same ID and revision / 同一版の矛盾を確認 |
| invalid_plot, invalid_observation, invalid_report | Repair the indicated input / 区画・観測・報告の入力不正 |
| not_received, draft_excluded | Check the absent report or pending draft / 報告の未着、下書きの除外 |
| confirmed, confirmed_zero, corrected | Confirmed total, verified zero or replacement / 確定、0の確認、訂正 |

JSON example options include `"mode":"strict"` and `"series":{"plant_set":"set-1"}`. A missing `survey_id` gives `survey_missing` in strict mode. With no IDs at all, `--mode compat` uses timestamps and marks numeric results `time_only`. Neither mode accepts mixed presence. Omit the column for legacy CSVs without IDs. An empty cell in a supplied ID column is a CSV error. See [rules](SPEC.md), [input](input.schema.json), [result](result.schema.json), [changes](CHANGELOG.md) and [independent checks](CONTRIBUTING.md).

JSON では `"mode":"compat"` や `"series":{"plant_set":"set-1"}` をルートに指定できます。調査 ID が全件ない場合、CSV は列を省略し、旧データで時刻比較が適切と確認できたときだけ `--mode compat` を使えます。数値には `time_only` が付きます。ID の有無が混在したら両モードとも保留です。列があるのにセルが空のときは CSV 入力エラーです。[判定仕様](SPEC.md)、[変更履歴](CHANGELOG.md)、[独自実装の検証と反例の共有](CONTRIBUTING.md)も参照してください。

## Stem diameter / 茎径

Which average do you need? `node stem.js` (Node 24) runs the same synthetic example as the slider. Both plants grow by 1 mm. Weighting each reading equally gives 11.6 → 9.4 mm. Giving each plant equal weight gives 10 → 11 mm. Use immutable measurement IDs and local months. Keep plants, method and version fixed within each house and cycle.

測定全体を代表する値には `per_measurement`、同じ各株に等しい重みを与えるには `equal_per_plant` を選びます。棟・作期ごとに株の集合や測定方法・版が変わる場合は保留します。各測定に固有の ID を付け、農場の時間帯で月をそろえます。

```python
import json
from pathlib import Path
from decide import aggregate

rows = json.loads(Path("stem-cases.json").read_text(encoding="utf-8"))[0]["input"][
    "observations"
]
for weighting in ("per_measurement", "equal_per_plant"):
    result = aggregate(rows, weighting=weighting)
    print(result["reason"], [g["mean_mm"] for g in result["groups"]])
```

JavaScript and TypeScript export `aggregate(rows, { weighting: "equal_per_plant" })` from `decide.mjs` and `decide.mts`. See [the rules](SPEC.md) for the input and results. Check `reason` before reading `groups`.

On a stem hold, `groups` is empty. `evidence` names the affected measurements and `checks` suggests the next action. If an ID is missing, inspect `invalid_fields` and the source data. No ID is invented.

茎径を集計できない場合は、対象の測定 ID と確認事項を返します。`invalid_fields` は入力不備のある項目です。

## Review a duplicate / 同じ調査の重複を確認する

A corrected value does not resolve two distinct record IDs. Use `resolution` only after the observer has checked the complete survey. The sample checks the references locally and cannot verify who approved a decision. Use synthetic reviewer IDs here.

同じ値に訂正しても、異なる ID の候補は残ります。確認者が採用と除外を決めた後に限り、JSON に `resolution` を指定します。確認者の認証・記録の保存は行いません。以下は合成例です。

```python
import json
from pathlib import Path
from decide import decide

cases = json.loads(Path("cases.json").read_text(encoding="utf-8"))
data = next(
    c["input"] for c in cases if c["name"] == "reviewer selects the first reading"
)
review = data.pop("resolution")
print(decide(data)["fruit"]["reason"])  # ambiguous_observation
print(decide({**data, "resolution": review})["fruit"])  # -15, A@1 and B@1
```


### Keeping earlier reviews / 過去の採否を残す

Use `python3 check.py observations.csv --plot tomato-a --resolution reviews.json` with the matching observation history. The file contains one choice or a nonempty array with one choice per reviewed survey. Keep the original observations and earlier reviews together. The comparison uses at most two choices, even when the history contains more.

```python
import json
from pathlib import Path
from decide import decide

cases = json.loads(Path("cases.json").read_text(encoding="utf-8"))
data = next(
    c["input"] for c in cases if c["name"] == "third survey retires the first review"
)
print(decide(data)["fruit"])
# change 12, evidence B@1 and D@1, ignored_resolutions ["S1"]
```

S1 contained two counts. The reviewer chose 112. S2 measured 128 and S3 measured 140. The latest pair now gives +12. `resolution` contains only choices applied to that pair. `ignored_resolutions` lists older survey IDs. Neither field is returned when there are no corresponding decisions. An unknown survey, a reference to another survey, or a stale active review gives `invalid_resolution`. Keep the complete history for the selected series.

例では S1 の112果を採用し、S2 の128果との差は＋16果です。S3 の140果が届いた後は、同じ採否を残したまま S2 と S3 の差＋12果を返します。`ignored_resolutions` は今回使わなかった調査 ID です。過去の採否が今も有効かを保証するものではありません。元の観測と採否を、選んだ系列ごとに一緒に渡してください。未知の調査、別調査の参照、直近の古い版への採否は保留します。

## Survey order / 調査の順序

S1 contains A at 09:00 (112) and C at 11:00 (132). S2 contains B at 10:00 (128). Even when A is accepted, the survey intervals overlap. Only use `survey_at` if the survey protocol establishes that time independently. Supply it on every selected row with a survey ID. Two points at exactly the same instant still share a bucket. A time chosen to force an answer would defeat the check.

調査の基準時刻が不明なら観測の時間幅を使います。候補が他の調査にまたがると、採否だけでは調査の順序を確定できません。例では、調査票で基準時刻を確認できた場合に限って比較します。

```python
import json
from pathlib import Path
from decide import decide

fixtures = json.loads(Path("cases.json").read_text(encoding="utf-8"))
by_name = {case["name"]: case["input"] for case in fixtures}
print(decide(by_name["a rejected time cannot reverse the change"])["fruit"]["reason"])
# survey_order_uncertain
print(decide(by_name["agreed survey instants resolve the overlap"])["fruit"]["change"])
# 16
```

Use `members` only for a fixed sample. When two lists are supplied, order is immaterial. Replacing a plant triggers `plants_changed`. Supplying a list for only one side gives `conditions_missing`. Without lists, assign a new `plant_set` whenever membership changes.

固定株の調査で `members` を使う場合は、株数と同じ件数の重複しない ID を指定します。順不同で照合し、片側の一覧がない場合は比較を保留します。一覧を省略するときは構成が変わるたびに株集合 ID を更新してください。
