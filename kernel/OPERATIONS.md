# 農場の表を点検し、比較を再現する

ローカル試作です。すべての例は合成データで、`kernel/` から実行します。[基本の週報](FARM.md) と同じ4類型に対応します。1回の呼び出しには、閲覧を許可された単一のデータ集合だけを渡してください。異なる組織の同名の棟や個体は区別できません。

## 1. 何が不足しているか

```sh
python3 -m cetra_kernel.farm examples/weekly-fruit.csv --farm greenhouse_vegetables --metric visible_fruit --audit
```

この表には、作期、数え方、調査番号の列がありません。3比較すべてが条件付きです。合計と1株平均で増減が逆になる例が1件あります。

`audit()` は各項目の有効件数、欠測・不正の件数、データ行番号（見出しを除き1から開始）、比較結果の件数と割合を返します。`input_columns_complete` は列の充足、`ready` は全比較が回答できたかを示します。撮影方法が変わると全セルが埋まっていても保留があり得ます。割合の分母は返した比較結果の数です。比較相手のない群は保留1件です。不正な行を飛ばして差を計算することはありません。

終了コードは準備完了で0、条件付きまたは保留があれば1、入力を解釈できない場合は2です。通常の `--summary` と `--audit` は農場名や観測値を出力しません。詳しい `--json` はグループ名や分母の内訳を含むため、手元で扱ってください。

調査日しか分からない観測は、その日のどの時刻にも起こり得ます。同じ日に別の調査があると、順序を確定できないため比較を保留します。午前0時を実測した行は `time_precision=instant` と時刻の両方を指定します。年だけの入力は年産に対応する指標でのみ使えます。

## 2. 延べ頭数・延べ株数・延べ面積

```sh
python3 -m cetra_kernel.farm examples/herd.csv --farm dairy --period-end exclusive --exposures examples/cow-days.csv --json
```

| 期間 | 乳量 | 延べ頭数 | 1頭1日あたり |
|---|---:|---:|---:|
| 6月1日から10日 | 4,000 kg | 40頭 × 10日 = 400頭日 | 10.0 kg |
| 6月11日から20日 | 4,410 kg | 40頭 × 5日 + 50頭 × 5日 = 450頭日 | 9.8 kg |

この例で乳量は410 kg増え、1頭1日あたりは0.2 kg減っています。

| 集計の指定 | 別表の4列 | 返す単位 |
|---|---|---|
| `dairy` / `milk` | `group,start,end,cows` | kg/頭/日 |
| `greenhouse_vegetables` / `harvest_per_plant` | `group,start,end,plants` | kg/株/日 |
| `greenhouse_vegetables` / `harvest` | `group,start,end,area` | kg/10a/日 |

別表の `area` はアールです。面積×日数を積算し、収穫量をその積算値で割って10倍します。`basis.exposure_totals` は換算前の延べ分母です。

- 別表は常に開始を含み終了を含まない区間で、集計表と同じ地域・同じグループの現地時刻で渡します。集計表の `--period-end` は別表の解釈に影響しません。日中の変更は時刻まで指定してください。時差や夏時間のある表は上流で同じ固定オフセットに揃えます。
- 境界をまたぐ区間は集計期間に切り分けます。まったく同じ区間と値の再送は1回だけ使います。期間の空白・重複、期間を通した延べ分母ゼロは保留です。`reasons` には問題のある側と区間が残ります。
- 別表を渡したときは別表を優先し、集計表にも固定分母があれば `schedule_overrides_static` で優先関係を記録します。欠測を固定値で埋めません。別表なしでは期間内の分母を一定と仮定します。

## 3. 農場定義と個体追跡

```sh
python3 -m cetra_kernel.farm examples/camera.csv --farm greenhouse_vegetables --metric visible_fruit --profile greenhouse_camera@1 --lang ja
```

1回目の比較は個体IDの並び順が逆でも同じ2株なので +1 果/株です。次の比較は信頼度が0.84で、例の閾値0.95に届かず保留です。終了コード1が期待結果です。

施設野菜の `visible_fruit` は、パッケージに同梱した `greenhouse_camera@1` を名前で指定できます。Python では `compare(rows, "greenhouse_vegetables", "visible_fruit", profile="greenhouse_camera@1")` と書きます。標準の項目名と例の日本語列名を認識します。

- 施設野菜の果数と果樹の着果数で `--strict` を使うときは `method` を確認します。目視の登録名は `visual`、`manual`、`目視`、`手計数`、`手数え` です。登録の判定には Unicode NFKC と大文字小文字の正規化を使います。前後の方法名の同一性は従来どおり照合します。
- `camera`、`カメラ`、`画像`、`画像解析`、`カメラ計測`、`AIカメラ`、`ドローン` は撮影面・検出器の版・追跡条件がなければ `camera_profile_required` で保留します。施設野菜は `greenhouse_camera@1`、果樹は `orchard_camera@1` が使えます。未知の方法は `method_unregistered` で保留します。通常モードでは他の条件が揃えば条件付きの値と未確認事項を返します。
- `unused_columns` は表にあって列対応に使われなかった列名です。撮影条件の列があるだけでは検査されません。入力者が誤って目視と記載した場合の検出はできません。
- `conditions_checked` は検査を実行した項目です。一致しなかった項目も含むので、必ず `status` と `reasons` を確認します。`conditions_unchecked` には証拠の不足や順序の保留で実施しなかった検査と、対象外のカメラ校正・遮蔽率が入ります。撮影・追跡設定がない目視の調査では両配列が空です。
- カメラの版や撮影面が異なれば保留します。追跡手法は同じ版で、個体 ID と株数が一致し、信頼度は両方とも 0.95 以上である必要があります。これは試用例の値です。閾値や要件を変えるときは別の定義名を使います。

[農場定義の例](examples/camera-profile.json) を複製します。実行コードは含められません。

- `id` は版付きの定義名、`farm` と `metric` は対象です。条件を変更したら版を更新し、入力と定義ファイルを一緒に保管します。
- `columns` は項目名から実際の列名への対応です。`same` で撮影面や検出器の版など、両方に必要で値の一致を求める項目を追加します。既定の比較条件は削除できません。`strict` と `period_end` も定義できます。
- 調査型の指標で `tracking.min_confidence` を指定すると、`members`（個体IDの配列または `|` 区切り）、`identity`（`stable` が必要）、`tracker`（手法名@版）、`confidence`（0から1）が必須です。2回の最小値を閾値と比較します。IDの重複は入力不正、対象数との不一致、入れ替わり、調査内だけのID、手法版の違いは保留です。
- この機能は上流が申告した対応関係とスコアを検査します。画像を再追跡せず、確率の校正も行いません。閾値は合成例の値であり、利用する機器や手法で検証が必要です。追跡指定なしの株平均から同じ株の増減は判断できません。

## 4. 訂正や撤回を当時の情報で再現する

```sh
python3 -m cetra_kernel.farm examples/fruit-history.json --farm greenhouse_vegetables --metric visible_fruit --observed-until 2026-12-14T23:59:59+09:00 --known-at 2026-12-16T00:00:00Z --json
```

[履歴例](examples/fruit-history.json) は12月14日の調査を15日に登録、18日に訂正、20日に撤回します。`--observed-until` を固定し、`--known-at` の日を16、19、21へ変えると、順に +1.6 果/株、−0.4 果/株、比較相手不足になります。

`snapshot(history, observed_until=..., known_at=...)` はJSON配列かそのパスを受け取ります。各版には `id`、正の整数の `revision`、観測時刻 `observed_at` とシステムが知った時刻 `recorded_at`、1件分の完全な `row` を入れます。撤回版には `row` を入れず `withdrawn: true` を指定します。同じ版を上書きしないでください。

両時刻はUTCオフセット付きで、境界を含みます。まず受信済みの版だけからIDごとに最大の版番号を選び、次に観測期限を適用します。訂正で観測時点が変わっても過去の版を復活させません。同一ID・同一版の矛盾はエラーです。観測時刻は表の対象時点または対象期間の終わりを過ぎているか、同時である必要があります。照合には観測時刻の現地オフセットを使います。終了日を含む集計（`period_end="inclusive"`）の観測時刻は、終了日の翌日午前0時以降にしてください。

`compare_history` では分母側も `exposure_history=`（CLI は `--exposures`）に同じJSON履歴形式で渡します。両方に同じ期限を適用します。記録と別の時点の分母を直接混ぜられません。再現対象は手元に保存された入力です。履歴の収集と認可、欠けた履歴の復元、過去版の定義の取得は行いません。

## 5. 集計関数の自動検査

```python
from cetra_kernel.farm import assert_comparisons, compare

def daily_change(rows, schedule):
    result, = compare(rows, "dairy", exposures=schedule)
    return result["value"]

assert_comparisons(daily_change, "dairy", with_exposures=True,
                   expanded=True, grading="value", make=list)
```

上の関数を自分のものに置き換えれば、そのまま pytest に組み込めます。`with_exposures=True` は2引数の関数を検査し、一定・増減逆転・空白・重複を扱います。通常の1引数の検査では `expanded=True` で変化なし、欠測、分母不足、時刻競合を追加します。両検査とも展開時は逆順と再送も試します。`profile=` は農場定義の追加条件と追跡条件を検査に含めます。入力を外部へ送らない関数を使ってください。

`check` は個別の結果を返します。配布前に、誤答、答えられたのに保留した件数、未検査、実行エラーを別々に確認してください。これらは合成例の結果です。現場での精度や特定AIの正答率を表しません。
