---
name: cetra-setup
description: "Compare crop observations and total harvest reports without counting drafts, old revisions or missing values. Use this skill when an app shows crop counts or harvest totals."
---

# Cetra · Python

Use Python to report what the tomato records can and cannot tell a grower.

1. In the demo folder, run `python3 example.py`. Read `sample.json` and `decide.py`.
2. For `sample.json`, expect fruit change `+16` (`comparable`) and confirmed harvest `null` (`draft_excluded`).
3. Run `python3 example.py cases.json`. All 132 cases must pass.
4. Build a standalone offline `index.html`. Show the fruit comparison and the harvest separately, each with its reason and record IDs. List what to check next. Label it as demo data.
5. Calculate the page from its embedded data. Do not hardcode the answers. Load two inputs from `cases.json` and compare the page with `expected`.
6. Report the page path and the checks you ran.

## Rules to keep with any farm data

- Show status, reason, notes and checks for each metric. Read fruit.basis before describing a numeric comparison. Do not claim individual plant identity from plant_set_and_count or separate surveys from time_only.
- Require survey IDs in strict mode. Never invent them from timestamps. Show time_only if the user chooses compat and every ID is missing. Display ignored_resolutions separately from applied choices.
- Keep every candidate when checking survey order. On survey_order_uncertain or survey_time_conflict, ask for the survey reference times. Never infer survey_at from the chosen count. Use members when fixed plant IDs are known. A review array is valid only as a whole.
- Compare counts only for the same plot, crop, counting method and plants. Use the chosen series when the file has multiple plant sets.
- Resolve revisions before applying an explicit series. Group by survey_id when supplied, even across different timestamps. If a comparison has competing IDs, show them all and ask which to use. Require crop, cycle, method and version in strict mode. Preserve rules, mode and any notes.
- Show available_series for a missing or unknown selection. Preserve resolution with its accepted and rejected revisions. Never make a review decision for the observer.
- A missing value is unknown. It is not zero.
- Add confirmed harvest reports only. Leave drafts out of the total and say so.
- A correction replaces the earlier revision. Do not add both.
- A change in fruit count is not new fruit set, yield or a forecast.
- When the records are not enough, return the reason and what to check. Do not guess.

These are sample rules for a local demo. They do not call a NOUNOU or Cetra service.
