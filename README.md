# Cetra

Can you compare two counts of visible fruit? Cetra checks the sampled plants, survey, method and revisions before it reports a change. When the evidence is incomplete it returns `null`, the reason and what to check next.

[Interactive demo](https://cetra.nounou.dev/#demo) · [日本語ガイド](GUIDE.md#日本語) · [Rules](SPEC.md) · [Changelog](CHANGELOG.md) · [Contribute](CONTRIBUTING.md)

## Try the same survey two ways

Use Python 3.9 or later from the repository root. The examples use synthetic tomato data and run offline without installing packages.

```sh
python3 check.py observations.csv --plot tomato-a
```

The same ten plants had 112 visible fruit on December 7 and 128 on December 14. The result cites both records and reports **+16 visible fruit**. These counts alone cannot tell us how many fruit set or were harvested.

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

- [Fruit and harvest](SPEC.md) · `decide` compares two survey groups and separately totals confirmed harvest reports. Corrections supersede earlier revisions. A review can resolve a duplicate only when the candidate versions still match.
- [Stem diameter](https://cetra.nounou.dev/#stem) · `aggregate` computes a monthly mean per measurement or per plant. In the example both plants grow by 1 mm, yet the mean across readings falls by 2.2 mm. [Run both calculations](GUIDE.md#stem-diameter--茎径).
- [Input](input.schema.json) and [result](result.schema.json) schemas describe `decide`. [Decision cases](cases.json) and [stem cases](stem-cases.json) include expected results for independent implementations.

## Run the checks

With Python 3.9+ and Node.js 24 installed, run the same checks as CI.

```sh
node scripts/generate.mjs --check
python3 scripts/test.py
```

For just one implementation, run `python3 example.py cases.json`, `node example.mjs cases.json` or `node example.mts cases.json`. To test your own implementation without loading the reference code, follow [the verification guide](CONTRIBUTING.md).

## 日本語

Cetra は、同じ株を同じ条件で調べたかを確かめ、見えている果数の差と根拠を返します。条件が不足していれば比較を保留します。収穫報告は確定分だけを集計します。

[日本語のデモ](https://cetra.nounou.dev/ja/#demo) と [手元の CSV で試す方法](GUIDE.md) を用意しました。反例は実際の農場データを含まない合成例にして、[投稿手順](CONTRIBUTING.md)をご覧ください。

## Scope and license

This repository starts with the rules, local code, synthetic fixtures and agent skills from the [0.3.0 sample ZIP](https://cetra.nounou.dev/samples/0.3.0/cetra-samples.zip). Repository documentation and test automation are maintained here. Pin a commit and the corresponding rules and test data together for reproducible results.

The sample software, associated documentation, synthetic data, tests and skills are available under the [MIT License](LICENSE). This repository does not grant rights to the NOUNOU, Cetra or CTE names, logos, websites, services or farm data. It contains no hosted service or production credentials.
