# 収穫作業と重量の対応を確認する

[日計の確認画面を作る・確認できる日数で優先順位を決める](FIELD.md)

「作業は記録したが重量は別の行に書いた」と「もう一つ収穫したが重量は未記入」は、どちらも数量欄が空です。確認前は両方の可能性を残します。**日誌が同じでも、担当者の確認なしに作業を集計対象から外しません。**

このフォルダで Python 3.9 以上を使います。通信は不要です。以下はすべて合成例です。

## 1. どの日誌から確認するか

```sh
python3 -m cetra_kernel.farm.reports examples/source-checks.csv --question mass_delta --resolution-template checks.json
```

[収穫表](examples/source-checks.csv)には6日分の記録があります。5組の比較に対して確認候補が3件あります。最初はどの組も重量差を回答できません。

| 出典 | この日誌だけで解消できる組数 | 他の日誌と一緒に確認する組数 |
|---|---:|---:|
| D2 | 2 | 0 |
| D4 | 1 | 1 |
| D5 | 0 | 1 |

D4とD5の間の1組を二重に数えないため、全件確認した場合の増分は最大4組です。最終日は独立した明細の重量そのものが欠けていて、確認後も保留します。

- ターミナルには件数だけが出ます。`additional_if_all_included` は全候補が記載済み重量に含まれると確認できた場合の増分です。`additional_by_checks_needed` は必要な確認件数別の組数です。
- 手元の `checks.json` は `impact.alone` の大きい順です。`impact.with_others` は他の確認も必要な組数です。`comparisons[].also_requires` に相手の日付と出典があります。複数の確認が必要な比較は各候補に現れるので、足し合わせないでください。
- 欠測のある日を消さず、同じ記録日の組を再計算します。影響件数は判定には使いません。
- `linked_work_rows` は確認候補に入った作業等の行数、`unmatched_work_rows` は対応づけられなかった行数です。`other_missing_rows` はそれ以外の空欄です。候補がなくても実際の収穫がゼロとは限りません。

## 2. 原表を見て、確認できたことだけを記入する

「この日誌の記載重量に、数量欄が空の収穫作業分はすべて含まれていますか」と担当者に確認します。未確認なら `decision` は null のままです。確認した場合はその欄だけに、次の形式で記入します。記入例は [source-reviewed.json](examples/source-reviewed.json) です。

```json
{
  "kind": "included",
  "covered_by": {"job@1": ["b@2", "c@1"]},
  "reviewer": "demo",
  "reviewed_at": "2026-06-12T07:00:00Z",
  "reason": "選別別の2明細に作業分を全量記載済み"
}
```

| kind | 確認内容 | 判定への影響 |
|---|---|---|
| included | 作業分はすべて記載済み。各作業の ID@版を、対象となる重量明細の ID@版のリストに対応づける | 作業だけを独立した欠測から外し、重量明細はそれぞれ1回だけ加算 |
| separate | 別途加算すべき収穫で重量が不足 | 量は保留。原表に訂正版を追加する。独立した非負量と確認した場合のみ、方向の判定で `--bounds` が使用可能 |
| unknown | 含まれるかを確定できない、または一部しか確認できない | 保留を維持 |

`separate` と `unknown` では `covered_by` を省きます。いずれも担当者、タイムゾーン付き確認時刻、理由が必要です。判断は同じ出典グループ全体に対して行います。作業ごとに扱いが違うときは原表の内訳を確認し、それまでは `unknown` にします。

```sh
python3 -m cetra_kernel.farm.reports examples/source-checks.csv --question mass_delta --resolutions examples/source-reviewed.json --summary
```

この例ではD2だけが記載済みです。重量差は最初の2組が −1.2 kg、−4.8 kg で、残る3組は保留となり終了コードは1です。自分で記入した場合は `examples/source-reviewed.json` を `checks.json` に置き換えます。通常の比較は全組回答なら0、保留を含めば1、入力エラーなら2です。確認票の書き出しは成功時0です。

### 自分の記録を使う場合

[原表の形式](TRIAL.md)に、次を加えます。1回の入力は、権限のある1組織の同じ作期・作物・集計条件に限定してください。

- 各行に固有の `id` と明示的な正整数の `revision`。複数明細にはそれぞれ異なる ID を付けます。
- `source_id`（出典ID、日誌ID）は元の日誌を示す安定した文字列です。日付や行番号から推測しません。同じ日・対象集合・範囲・出典で、工程や既知の作物IDが矛盾しない行を確認候補にします。出典不明は結びません。
- `role=work` は数量を持たない作業です。値・単位は空にします。`role=independent` は独立した数量明細で、値が空なら通常の欠測です。ゼロは 0 と単位を記します。出典付きの旧形式 `unreported` で値・単位ともに空なら、作業に該当するかの確認候補に含めます。
- 値・単位が不正な明細や合計と内訳の混在を作業扱いして除外することはできません。複数拠点の集合は `--joint` を指定し、拠点への配分は行いません。確認票は `--daily-kg`、`--site`、従来の `--selections` とは併用できません。
- 収穫の確認票は `mass_delta` で作ります。同じ表の `mass_direction` にも使えます。未確認の作業は `--bounds` を指定しても独立した追加収穫とはみなしません。
- Python では `form, stats = resolution_form(rows, "mass_delta")`、記入後に `compare_reports(rows, "mass_delta", resolutions=form)` と呼べます。両関数は `cetra_kernel.farm.reports` にあります。

## 3. 生育調査の再測定と別標本を分ける

```sh
python3 -m cetra_kernel.farm.reports examples/survey-checks.csv --question pooled_mean_direction --resolution-template surveys.json
python3 -m cetra_kernel.farm.reports examples/survey-checks.csv --question pooled_mean_direction --resolutions examples/survey-reviewed.json
```

[生育の表](examples/survey-checks.csv) と [記入例](examples/survey-reviewed.json) を照合します。初日は同じ標本の再測定で2回目の 11 mm を採用。次は別標本で 6 mm を1株、14 mm を3株として、平均は (6×1 + 14×3) ÷ 4 = 12 mm です。報告平均は 1 mm 増えました。同じ株を追跡した結果かどうかは判定していません。

| kind | 必要な情報 |
|---|---|
| repeat | 同一標本の再測定。`accepted` に採用する1件を指定。加重平均の問いでは採用した1件の `sample_counts` も指定 |
| disjoint | 重複しない別標本と確認した場合のみ、全候補の ID@版と標本数を `sample_counts` に記入 |
| single | 報告が1件で標本数のみ不足する場合。その1件の `sample_counts` を記入 |
| unknown | 再測定か別標本か不明。保留 |

条件の違う候補を採否でまとめたり、原表に明記された標本数や非重複の情報を上書きしたりすることはできません。`mean_direction` では候補間で方向が一致するかを調べます。確認票では `repeat` と `unknown` だけを使い、標本数は指定しません。生育の `held_pairs` は関係する保留組数です。確認によって必ず回答できる組数ではありません。

## 4. 現場の正解と照合する

確認票と採点用の正解票を分けます。担当者には比較結果を見せる前に原表と空の正解票を渡します。

```sh
python3 -m cetra_kernel.farm.reports examples/source-checks.csv --question mass_delta --resolutions examples/source-reviewed.json --review-template labels.json
python3 -m cetra_kernel.farm.reports examples/source-checks.csv --question mass_delta --resolutions examples/source-reviewed.json --score examples/source-labels.json --summary
```

[正解票の合成例](examples/source-labels.json) は5組とも一致します。自分の試験では空の `labels.json` に[採点方法](TRIAL.md)に従って記入し、同じ条件の `--score` で指定してください。

- `expected_by_observed` は行が現場の正解、列が判定結果です。回答すべきところを保留した場合と、保留すべきところで答えた場合を区別します。
- `error_percent` の分母は正解を記入した組数です。`direction_checks` は双方に値がある組だけを数え、増減の逆転とゼロとの取り違えを分けます。どちらも分母がゼロなら null です。
- 原票の訂正や候補追加で確認の前提が変わったときは新しい確認票を作ります。採点用の正解は `--carry` で内容の変わらない比較だけを引き継げます。確認情報は `basis.record_checks` に残ります。
- 確認票と正解票には日付・識別子・担当者が含まれます。上書きせず所有者だけが読み書きできるファイルに保存します。入力元と同じ管理範囲に保管してください。担当者名は自己申告で、認証や電子署名の機能はありません。
