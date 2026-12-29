'use strict';

// Synthetic monthly measurements. Same two plants and protocol in both months.
function stemComparison(repeats) {
  if (!Number.isInteger(repeats) || repeats < 1 || repeats > 9)
    throw new RangeError('Use 1 to 9 measurements');
  const run =
    typeof module !== 'undefined' && module.exports ? require('./decide.mts').aggregate : aggregate;
  const rows = [];
  function add(month, plant_id, stem_diameter, count) {
    for (let i = 0; i < count; i++)
      rows.push({
        id: String(rows.length + 1),
        house: 'house-a',
        cycle: 'c1',
        month,
        plant_id,
        method: 'caliper',
        method_version: '1',
        unit: 'mm',
        stem_diameter,
      });
  }
  add('2026-11', 'A', 8, 1);
  add('2026-11', 'B', 12, repeats);
  add('2026-12', 'A', 9, repeats);
  add('2026-12', 'B', 13, 1);
  const pooled = run(rows, { weighting: 'per_measurement' }).groups;
  const equal = run(rows, { weighting: 'equal_per_plant' }).groups;
  const month = (i) => ({ pooled: pooled[i].mean_mm, equal: equal[i].mean_mm });
  return { before: month(0), after: month(1) };
}
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { stemComparison };
  if (require.main === module) console.log(JSON.stringify(stemComparison(9), null, 2));
}
