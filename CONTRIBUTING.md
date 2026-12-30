# Independent checks / 別実装で確かめる

1. Read SPEC.md, input.schema.json, result.schema.json, stem-input.schema.json and stem-result.schema.json. Give your implementation only the `input` object from each case in cases.json, including invalid examples.
2. Write a JSON array of your decisions to answers.json in the original case order. Do not copy the expected results. Preserve array order, nulls and types. JSON object key order is immaterial.
3. Run `python3 verify.py answers.json`. The checker imports no reference implementation. It exits 0 on a match, 1 on a mismatch and 2 on invalid input.
4. For an independent exercise, give the implementer the specification, the four schemas and the input arrays emitted below. The evaluator keeps the case files with their answers and runs the verifier after receiving the outputs. These public fixtures are examples, not a blind test. For a blind check, set aside independent synthetic inputs and expected results before the exercise. Record any point where two readings of the spec produce different results. Report the smallest input that distinguishes them.

Run `python3 scripts/test_migration.py` for local CSV audit checks. Run `python3 scripts/test_windows.py` for the independent ordering check against Python. It enumerates all sequences consistent with the partial order of two to four nonzero survey intervals over eight instants. Across 35,931 unordered interval combinations, including repeats, 153 admit one latest pair and 35,778 require review. These counts measure synthetic coverage only.

## Order and replay / 順序変更と再送

```sh
python3 verify.py --expanded --emit-inputs > inputs.json
python3 verify.py --expanded --stem --emit-inputs > stem-inputs.json
```

Process each input array with your own program. Save its output arrays to `answers.json` and `stem-answers.json` respectively. Use the same flags for checking. The files contain no expected answers. The two calls below verify every field of the returned objects.

```sh
python3 verify.py --expanded answers.json
python3 verify.py --expanded --stem stem-answers.json
```

For 132 decision fixtures, the checker enumerates every ordering of both arrays, separately and in combination, once with the original multiplicity and once with both arrays doubled (5,944 checks). For 17 stem fixtures it tests the given and reversed orders with and without replay (68 checks). Use `--stem` alone for the original stem fixtures. Run expansion only on the packaged fixtures because the permutation count grows factorially.

参照実装を渡さず、仕様とスキーマ、検証データ、照合ツールだけで試せます。上の2種類の入力配列を独自実装で処理し、結果配列を同じ順番で保存します。判定は全順列と再送、茎径は逆順と再送を検証します。仕様から一意に決められない箇所は最小の入力例と一緒にお知らせください。

The reference test runner (`python3 scripts/test.py`) also checks 4,536 interval combinations against an independent order calculation. One interval and up to four point surveys share eight possible instants. A survey can be selected only if it starts after every other remaining survey ends. Separate seeded tests compare implementations on 4,096 inputs including shuffled replays. These development checks do not change the input arrays emitted by `verify.py`.

## Known counterexamples / 再現できる反例

| Fixture | Expected behavior |
|---|---|
| third survey retires the first review | Keep the earlier review while comparing the two new surveys. |
| strict will not count a recount as a new survey | Require survey IDs before declaring two measurements comparable. |
| a rejected time cannot reverse the change | Hold if another survey falls inside the reviewed interval. |
| overlap crosses the previous survey boundary | Check which surveys belong in the pair before applying any choice. |
| reused set with one replacement | Compare member IDs even if the set ID was reused. |
| parallel sets require an explicit choice | Offer both series. Never select a set by sorting IDs. |
| a revision invalidates the old review | Check the new revision before reusing a decision. |
| a different mix of measurements | A falling pooled mean can coexist with growth in both plants. |

## Reporting a counterexample / 反例の共有

Open an issue using **Agricultural data counterexample**. Give the rules version, your question, a minimal synthetic input, actual and expected results, and the evidence or next check that justifies your expectation. A small reproducible example is useful even if you have no proposed code change. For questions about the specification, describe two plausible interpretations and an input that distinguishes them.

Use invented records throughout. Do not paste farm data, real identifiers, reviewer names, private source, screenshots, logs or credentials. Follow [SECURITY.md](SECURITY.md) for sensitive reports.

反例は Issues の「Agricultural data counterexample」から投稿できます。利用した版、問い、最小の合成入力、実際の判定、期待する判定と根拠を記載してください。日本語でも歓迎します。実データ、個人情報、認証情報は含めないでください。

## Pull requests

1. Explain the question and add the smallest synthetic case that distinguishes the outcomes. Give each case a unique `name`, `input` and a manually reasoned `expected`. For deliberately malformed input envelopes add `input_schema_valid: false` at fixture level. Use `cases.json` for decisions or `stem-cases.json` for aggregation. Keep expanded cases small, since decision checks enumerate every ordering.
2. Update [SPEC.md](SPEC.md) and applicable schemas before implementing a rule change. Explain how existing consumers handle the new result. Record the change in [CHANGELOG.md](CHANGELOG.md). Keep already published versions reproducible.
3. Edit `decide.py` and `decide.mts` together. Run `node scripts/generate.mjs` with Node 24 to regenerate `decide.mjs`, then `python3 scripts/test.py`. Describe the checks run and anything still uncertain.
4. Inspect your diff for real data before pushing. Send a focused pull request. Maintainers review the evidence, compatibility, privacy and test coverage. Use only work you have permission to contribute under the [MIT License](LICENSE).

Discuss disagreements with specific examples. Be respectful of contributors and growers. Use the [private contact form](https://www.cte-agri.com/contact) for conduct concerns. Passing the checks describes results for a particular rules version and does not confer trademark certification.
