// Local tomato example. Pass one plot and one reporting period.
const RULES = '0.5.0';
type Mode = 'strict' | 'compat';
type Revision = { plot?: string; id: string; revision: number };
export type Observation = Revision & {
  at: string;
  survey_id?: string;
  survey_at?: string;
  members?: string[];
  plant_set: string;
  plants: number;
  fruit_count: number | null;
  crop?: string;
  cycle?: string;
  method?: string;
  method_version?: string;
};
export type HarvestReport = Revision & { status: 'draft' | 'confirmed'; kg: number };
export type Resolution = {
  survey_id: string;
  accepted: string;
  rejected: string[];
  reason: 'duplicate_count';
  resolved_by: string;
};
export type Plot = {
  resolution?: Resolution | Resolution[];
  mode?: Mode;
  series?: Series;
  plot: string;
  observations?: Observation[];
  harvest_reports?: HarvestReport[];
};
export type Status =
  | 'answered'
  | 'insufficient_data'
  | 'selection_required'
  | 'review_required'
  | 'invalid_input';
export type Basis = {
  membership: 'member_ids' | 'plant_set_and_count';
  survey_identity: 'explicit_id' | 'time_only';
  temporal_order: 'survey_at' | 'disjoint_intervals' | 'observation_time';
  method: 'same_version' | 'assumed';
  assumed_conditions: string[];
};
type Fruit = {
  status: Status;
  basis?: Basis;
  resolution?: Resolution | Resolution[];
  available_series?: Series[];
  superseded?: string[];
  ignored_invalid?: string[];
  ignored_resolutions?: string[];
  notes?: string[];
  invalid_fields?: string[];
  change: number | null;
  reason: string;
  evidence: string[];
};
type Harvest = {
  status: Status;
  invalid_fields?: string[];
  confirmed_kg: number | null;
  reason: string;
  included: string[];
  excluded: string[];
  notes?: string[];
};
export type Decision = {
  rules: string;
  mode: Mode | null;
  series?: Series;
  plot: string | null;
  fruit: Fruit;
  harvest: Harvest;
  checks: string[];
};

const stamp =
  /^[1-9]\d{3}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])T([01]\d|2[0-3]):[0-5]\d:[0-5]\d(\.\d{1,6})?(Z|[+-]([01]\d|2[0-3]):[0-5]\d)$/;
function instant(at: string): bigint | null {
  if (typeof at !== 'string' || !stamp.test(at)) return null;
  const day = at.slice(0, 10);
  if (new Date(day + 'T00:00:00Z').toISOString().slice(0, 10) !== day) return null;
  const fraction = at.match(/\.(\d+)/)?.[1] ?? '';
  const seconds = Date.parse(at.replace(/\.\d+/, ''));
  return BigInt(seconds) * 1000n + BigInt(fraction.padEnd(6, '0'));
}

const text = (s: unknown) => typeof s === 'string' && s.length > 0 && s.trim() === s;
const whole = (n: number, min: number) => Number.isSafeInteger(n) && n >= min;
const named = (row: Revision) => text(row?.id) && whole(row.revision, 1);
const ref = (row: Revision) => row.id + '@' + row.revision;
const byId = (a: Revision, b: Revision) =>
  a.id < b.id ? -1 : a.id > b.id ? 1 : a.revision - b.revision;

// Report every conflict, including ones after the first bad revision.
function distinct<T extends Revision>(
  input: T[],
  valid: (r: T) => boolean,
  values: (r: T) => unknown[],
) {
  const seen = new Map<string, T>();
  const invalid = new Set<string>();
  const conflict = new Set<string>();
  let malformed = !Array.isArray(input);
  if (Array.isArray(input)) {
    for (const row of input) {
      if (!named(row) || !valid(row)) {
        malformed = true;
        if (named(row)) invalid.add(ref(row));
        continue;
      }
      const key = ref(row);
      const prior = seen.get(key);
      if (!prior) seen.set(key, row);
      else if (values(row).some((v, i) => v !== values(prior)[i])) conflict.add(key);
    }
  }
  return {
    rows: [...seen.values()],
    malformed,
    invalid: [...invalid].sort(),
    conflict: [...conflict].sort(),
  };
}

function latest<T extends Revision>(rows: T[]): T[] {
  const current = new Map<string, T>();
  for (const row of rows) {
    if (row.revision > (current.get(row.id)?.revision ?? 0)) current.set(row.id, row);
  }
  return [...current.values()];
}

function holdStatus(reason: string): Exclude<Status, 'answered'> {
  if (['series_required', 'series_not_found', 'invalid_weighting'].includes(reason))
    return 'selection_required';
  if (
    [
      'insufficient_history',
      'observation_missing',
      'conditions_missing',
      'survey_missing',
      'not_received',
    ].includes(reason)
  )
    return 'insufficient_data';
  if (
    [
      'invalid_plot',
      'invalid_mode',
      'invalid_series',
      'invalid_observation',
      'invalid_report',
      'invalid_measurement',
      'unsupported_as_of',
    ].includes(reason)
  )
    return 'invalid_input';
  return 'review_required';
}

const holdFruit = (reason: string, evidence: string[] = []): Fruit => ({
  change: null,
  status: holdStatus(reason),
  reason,
  evidence,
});
const conditions = ['crop', 'cycle', 'method', 'method_version'] as const;
const seriesKeys = ['plant_set', ...conditions] as const;
type SeriesKey = (typeof seriesKeys)[number];
type Series = Partial<Record<SeriesKey, string>>;
const countOK = (r: Observation) => r.fruit_count === null || whole(r.fruit_count, 0);

function identityErrors(rows: Revision[], plot: string) {
  const fields = new Set<string>(),
    refs = new Set<string>();
  if (Array.isArray(rows))
    for (const row of rows) {
      if (!row || typeof row !== 'object' || Array.isArray(row)) {
        fields.add('row');
        continue;
      }
      if (!text(row.id)) fields.add('id');
      if (!whole(row.revision, 1)) fields.add('revision');
      if ('plot' in row && row.plot !== plot) {
        fields.add('plot');
        if (named(row)) refs.add(ref(row));
      }
    }
  return { fields: [...fields].sort(), refs: [...refs].sort() };
}

function validSeries(s: Series) {
  return (
    s &&
    typeof s === 'object' &&
    !Array.isArray(s) &&
    Object.keys(s).length > 0 &&
    Object.keys(s).every((k) => seriesKeys.includes(k as SeriesKey) && text(s[k as SeriesKey])) &&
    'method' in s === 'method_version' in s
  );
}

function seriesHold(reason: string, rows: Observation[]): Fruit {
  const choices = new Map<string, Series>();
  for (const row of rows) {
    const key: Series = { plant_set: row.plant_set };
    if (row.crop) key.crop = row.crop;
    if (row.cycle) key.cycle = row.cycle;
    if (row.method && row.method_version) {
      key.method = row.method;
      key.method_version = row.method_version;
    }
    choices.set(JSON.stringify(key), key);
  }
  const available_series = [...choices.values()].sort((a, b) => {
    for (const k of seriesKeys) {
      const x = a[k] ?? '',
        y = b[k] ?? '';
      if (x !== y) return x < y ? -1 : 1;
    }
    return 0;
  });
  return { ...holdFruit(reason, rows.map(ref).sort()), available_series };
}

// Canonicalize on a copy. Record identity and comparisons ignore member order.
function members(row: Observation) {
  return row.members && JSON.stringify([...row.members].sort());
}

function validChoice(choice: Resolution) {
  return (
    choice &&
    typeof choice === 'object' &&
    !Array.isArray(choice) &&
    Object.keys(choice).length === 5 &&
    text(choice.survey_id) &&
    text(choice.resolved_by) &&
    choice.reason === 'duplicate_count' &&
    text(choice.accepted) &&
    Array.isArray(choice.rejected) &&
    choice.rejected.length > 0 &&
    choice.rejected.every(text)
  );
}

// Identify an older survey without revalidating the old decision.
function historicalRefs(group: Observation[], choice: Resolution) {
  const revisions = new Map(group.map((row) => [row.id, row.revision]));
  for (const value of [choice.accepted, ...choice.rejected]) {
    const at = value.lastIndexOf('@');
    const key = value.slice(0, at);
    const rev = value.slice(at + 1);
    if (at < 1 || !/^[1-9][0-9]{0,15}$/.test(rev) || Number(rev) > (revisions.get(key) ?? 0))
      return false;
    revisions.delete(key);
  }
  return true;
}

// A choice inside the pair covers the complete bucket at the current revisions.
function review(group: Observation[], decision: Resolution): Resolution | undefined {
  const refs = new Set(group.map(ref));
  if (
    !refs.delete(decision.accepted) ||
    decision.rejected.length !== refs.size ||
    !decision.rejected.every((r) => refs.delete(r))
  )
    return;
  for (const row of group) {
    if (
      row.survey_id !== decision.survey_id ||
      !countOK(row) ||
      row.fruit_count === null ||
      row.plants !== group[0].plants ||
      members(row) !== members(group[0]) ||
      seriesKeys.some((k) => !(k in row) || row[k] !== group[0][k])
    )
      return;
  }
  return { ...decision, rejected: [...decision.rejected].sort() };
}

function compareFruit(
  rows: Observation[],
  plot: string,
  mode: Mode | null,
  series?: Series,
  resolution?: Resolution | Resolution[],
): Fruit {
  if (!mode) return holdFruit('invalid_mode');
  if (series !== undefined && !validSeries(series)) return holdFruit('invalid_series');
  const { fields, refs } = identityErrors(rows, plot);
  if (fields.length) return { ...holdFruit('invalid_observation', refs), invalid_fields: fields };
  if (!Array.isArray(rows)) return holdFruit('invalid_observation');
  // Resolve revisions before filtering. A correction may move to another series.
  const heads = new Map(latest(rows).map((r) => [r.id, r.revision]));
  const current = rows.filter((r) => r.revision === heads.get(r.id));
  const older = new Set(rows.filter((r) => r.revision !== heads.get(r.id)).map(ref));
  const fruit = selectFruit(current, mode, series ?? {}, resolution);
  if (older.size) fruit.superseded = [...older].sort();
  return fruit;
}

function selectFruit(
  input: Observation[],
  mode: Mode,
  series: Series,
  resolution?: Resolution | Resolution[],
): Fruit {
  const { rows, malformed, invalid, conflict } = distinct(
    input,
    (r) =>
      instant(r.at) !== null &&
      (!('survey_at' in r) || ('survey_id' in r && instant(r.survey_at!) !== null)) &&
      text(r.plant_set) &&
      whole(r.plants, 1) &&
      (!('members' in r) ||
        (Array.isArray(r.members) &&
          r.members.every(text) &&
          r.members.length === r.plants &&
          new Set(r.members).size === r.plants)) &&
      (!('survey_id' in r) || text(r.survey_id)) &&
      conditions.every((k) => !(k in r) || text(r[k])),
    (r) => [
      instant(r.at),
      instant(r.survey_at!),
      r.survey_id,
      r.plant_set,
      r.plants,
      members(r),
      countOK(r),
      countOK(r) ? r.fruit_count : null,
      ...conditions.map((k) => r[k]),
    ],
  );
  if (malformed) return holdFruit('invalid_observation', invalid);
  if (conflict.length) return holdFruit('revision_conflict', conflict);

  // Unknown filter fields cannot prove that a row belongs to a different series.
  const keys = seriesKeys.filter((k) => k in series);
  const selected = rows.filter((r) => keys.every((k) => !(k in r) || r[k] === series[k]));
  const missing = selected
    .filter((r) => keys.some((k) => !(k in r)))
    .map(ref)
    .sort();
  if (missing.length) return holdFruit('conditions_missing', missing);
  if (keys.length && !selected.length) return seriesHold('series_not_found', rows);
  const surveys = selected.some((r) => 'survey_id' in r);
  const ungrouped = selected.filter((r) => !('survey_id' in r));
  if ((mode === 'strict' || surveys) && ungrouped.length)
    return holdFruit('survey_missing', ungrouped.map(ref).sort());

  // Group a survey before ordering it. Never break a tie by choosing a record ID.
  const groups = new Map<bigint | string, Observation[]>();
  for (const row of selected) {
    const key = row.survey_id ?? instant(row.at)!;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(row);
  }
  const explicit = selected.some((r) => 'survey_at' in r);
  const badTimes = new Set<string>();
  const timeline = new Map<bigint, { start: bigint; groups: number; rows: Observation[] }>();
  for (const group of groups.values()) {
    let start: bigint | undefined;
    let end: bigint | undefined;
    for (const row of group) {
      if (explicit && !('survey_at' in row)) {
        badTimes.add(ref(row));
        continue;
      }
      const at = instant(explicit ? row.survey_at! : row.at)!;
      if (start === undefined || at < start) start = at;
      if (end === undefined || at > end) end = at;
    }
    if (start === undefined || end === undefined) continue;
    if (explicit && start !== end) {
      for (const row of group) badTimes.add(ref(row));
      continue;
    }
    const bucket = timeline.get(end) ?? { start, groups: 0, rows: [] as Observation[] };
    if (start < bucket.start) bucket.start = start;
    bucket.groups++;
    for (const row of group) bucket.rows.push(row);
    timeline.set(end, bucket);
  }
  if (badTimes.size) return holdFruit('survey_time_conflict', [...badTimes].sort());
  if (new Set(selected.map((r) => r.plant_set)).size > 1 && (selected.length > 2 || timeline.size === 1))
    return seriesHold('series_required', selected);

  // Prove both the order and the membership of the latest pair before review.
  const ends = [...timeline.keys()].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  const times = ends.slice(-2);
  for (let i = ends.length - times.length; i < ends.length; i++) {
    const t = ends[i];
    const { start, groups: count } = timeline.get(t)!;
    if ((count > 1 && start < t) || (i > 0 && start <= ends[i - 1])) {
      const cutoff = times.map((time) => timeline.get(time)!.start).reduce((a, b) => (a < b ? a : b));
      const refs = ends
        .filter((end) => end >= cutoff)
        .flatMap((end) => timeline.get(end)!.rows.map(ref));
      return holdFruit('survey_order_uncertain', refs.sort());
    }
  }

  const applied = new Map<bigint, Resolution>();
  const unused = new Set<string>();
  if (resolution !== undefined) {
    const choices = Array.isArray(resolution) ? resolution : [resolution];
    const active = new Map<string, bigint>();
    for (const t of times)
      for (const row of timeline.get(t)!.rows) {
        if (row.survey_id !== undefined) active.set(row.survey_id, t);
      }
    for (const choice of choices) {
      if (!validChoice(choice)) break;
      const survey = choice.survey_id;
      const group = groups.get(survey);
      if (!group) break;
      const t = active.get(survey);
      if (t === undefined) {
        if (unused.has(survey) || !historicalRefs(group, choice)) break;
        unused.add(survey);
        continue;
      }
      if (applied.has(t)) break;
      const decision = review(timeline.get(t)!.rows, choice);
      if (!decision) break;
      applied.set(t, decision);
    }
    if (!choices.length || applied.size + unused.size !== choices.length)
      return holdFruit('invalid_resolution', selected.map(ref).sort());
  }
  const pair = times.flatMap((t) => {
    const rows = timeline.get(t)!.rows;
    const choice = applied.get(t);
    return choice ? rows.filter((r) => ref(r) === choice.accepted) : rows.sort(byId);
  });
  const fruit = comparePair(pair, times.length, mode, surveys);
  const ignored = selected
    .filter((r) => !countOK(r) && !pair.includes(r))
    .map(ref)
    .sort();
  if (applied.size) {
    const ordered = times.filter((t) => applied.has(t)).map((t) => applied.get(t)!);
    fruit.resolution = Array.isArray(resolution) ? ordered : ordered[0];
  }
  if (unused.size) fruit.ignored_resolutions = [...unused].sort();
  if (ignored.length) fruit.ignored_invalid = ignored;
  return fruit;
}

function comparePair(pair: Observation[], timeCount: number, mode: Mode, surveys: boolean): Fruit {
  const invalid = pair
    .filter((r) => !countOK(r))
    .map(ref)
    .sort();
  if (invalid.length) return holdFruit('invalid_observation', invalid);
  const evidence = pair.map(ref);
  const hold = (reason: string) => holdFruit(reason, evidence);
  if (pair.length > timeCount) return hold('ambiguous_observation');
  if (pair.length < 2) return hold('insufficient_history');
  const [a, b] = pair;
  if (a.fruit_count === null || b.fruit_count === null) return hold('observation_missing');
  const absent = conditions.some((k) => !(k in a));
  if (
    'members' in a !== 'members' in b ||
    conditions.some((k) => k in a !== k in b) ||
    'method' in a !== 'method_version' in a ||
    (absent && mode === 'strict')
  )
    return hold('conditions_missing');
  if (a.crop !== b.crop) return hold('crop_changed');
  if (a.cycle !== b.cycle) return hold('cycle_changed');
  if (a.method !== b.method || a.method_version !== b.method_version) return hold('method_changed');
  if (a.plant_set !== b.plant_set || a.plants !== b.plants || members(a) !== members(b))
    return hold('plants_changed');
  const notes = surveys ? [] : ['time_only'];
  if (absent) notes.push('conditions_assumed');
  return {
    change: b.fruit_count - a.fruit_count,
    reason: 'comparable',
    status: 'answered',
    basis: {
      membership: 'members' in a ? 'member_ids' : 'plant_set_and_count',
      survey_identity: surveys ? 'explicit_id' : 'time_only',
      temporal_order:
        'survey_at' in a ? 'survey_at' : surveys ? 'disjoint_intervals' : 'observation_time',
      method: 'method' in a ? 'same_version' : 'assumed',
      assumed_conditions: conditions.filter((k) => !(k in a)),
    },
    evidence,
    ...(notes.length ? { notes } : {}),
  };
}

// Round each report to grams using its decimal digits, before adding.
function grams(kg: number) {
  if (kg < 0.0005) return 0;
  const [units, fraction = ''] = String(kg).split('.');
  const digits = fraction.padEnd(4, '0');
  return Number(units) * 1000 + Number(digits.slice(0, 3)) + Number(digits[3] >= '5');
}
const holdHarvest = (reason: string, excluded: string[] = []): Harvest => ({
  confirmed_kg: null,
  status: holdStatus(reason),
  reason,
  included: [],
  excluded,
});
function totalHarvest(reports: HarvestReport[], plot: string): Harvest {
  const { fields, refs } = identityErrors(reports, plot);
  if (fields.length) return { ...holdHarvest('invalid_report', refs), invalid_fields: fields };
  const { rows, malformed, invalid, conflict } = distinct(
    reports,
    (r) =>
      ['draft', 'confirmed'].includes(r.status) && Number.isFinite(r.kg) && r.kg >= 0 && r.kg <= 1e9,
    (r) => [r.status, r.kg],
  );
  if (malformed) return holdHarvest('invalid_report', invalid);
  if (conflict.length) return holdHarvest('revision_conflict', conflict);
  if (!rows.length) return holdHarvest('not_received');
  const confirmed = rows.filter((r) => r.status === 'confirmed');
  const used = new Set(latest(confirmed).sort(byId));
  const waiting = latest(rows).some((r) => r.status === 'draft');
  const corrected = used.size < confirmed.length;
  let sum = 0;
  for (const row of used) {
    sum += grams(row.kg);
    if (sum > 1e12) return holdHarvest('invalid_report', rows.map(ref).sort());
  }
  const rounded = [...used].some((r) => r.kg > 0 && r.kg < 0.0005);
  const zero = used.size > 0 && !sum && !rounded;
  const reason = waiting
    ? 'draft_excluded'
    : corrected
      ? 'corrected'
      : zero
        ? 'confirmed_zero'
        : 'confirmed';
  const notes = [];
  if (waiting && corrected) notes.push('corrected');
  if ((waiting || corrected) && zero) notes.push('confirmed_zero');
  if (rounded) notes.push('rounded_to_zero');
  return {
    confirmed_kg: used.size ? sum / 1000 : null,
    status: used.size ? 'answered' : 'review_required',
    reason,
    included: [...used].map(ref),
    excluded: rows
      .filter((r) => !used.has(r))
      .sort(byId)
      .map(ref),
    ...(notes.length ? { notes } : {}),
  };
}

const actions = new Map([
  ['invalid_mode', 'verify_mode'],
  ['invalid_series', 'verify_series'],
  ['series_required', 'select_series'],
  ['series_not_found', 'verify_series'],
  ['invalid_resolution', 'review_resolution'],
  ['survey_order_uncertain', 'verify_survey_time'],
  ['survey_time_conflict', 'verify_survey_time'],
  ['survey_missing', 'verify_survey'],
  ['invalid_observation', 'review_observations'],
  ['insufficient_history', 'add_observation'],
  ['ambiguous_observation', 'verify_observation'],
  ['observation_missing', 'check_observation'],
  ['plants_changed', 'recount_same_plants'],
  ['method_changed', 'verify_method'],
  ['crop_changed', 'verify_crop'],
  ['cycle_changed', 'verify_cycle'],
  ['conditions_missing', 'verify_conditions'],
  ['invalid_report', 'review_harvest_reports'],
  ['not_received', 'request_harvest_report'],
  ['draft_excluded', 'confirm_harvest_report'],
]);

export function decide(input: Plot): Decision {
  const raw = input?.mode === undefined ? 'strict' : input.mode;
  const mode = raw === 'compat' || raw === 'strict' ? raw : null;
  const meta = { rules: RULES, mode };
  if (!text(input?.plot)) {
    return {
      ...meta,
      plot: null,
      fruit: holdFruit('invalid_plot'),
      harvest: holdHarvest('invalid_plot'),
      checks: ['specify_plot'],
    };
  }
  const { plot, observations = [], harvest_reports = [] } = input;
  if ('as_of' in input) {
    return {
      ...meta,
      plot,
      fruit: holdFruit('unsupported_as_of'),
      harvest: holdHarvest('unsupported_as_of'),
      checks: ['provide_snapshot'],
    };
  }
  const fruit = compareFruit(observations, plot, mode, input.series, input.resolution);
  const series =
    mode && input.series && validSeries(input.series)
      ? {
          series: Object.fromEntries(
            seriesKeys.filter((k) => k in input.series!).map((k) => [k, input.series![k]]),
          ),
        }
      : {};
  const harvest = totalHarvest(harvest_reports, plot);
  const checks = [
    fruit.reason === 'revision_conflict' ? 'review_observations' : actions.get(fruit.reason),
    harvest.reason === 'revision_conflict' ? 'review_harvest_reports' : actions.get(harvest.reason),
  ].filter((x): x is string => !!x);
  return { ...meta, ...series, plot, fruit, harvest, checks };
}

export type StemReading = {
  id: string;
  house: string;
  cycle: string;
  month: string;
  plant_id: string;
  method: string;
  method_version: string;
  stem_diameter: number;
  unit: 'mm';
};
type Weighting = 'equal_per_plant' | 'per_measurement';

// Monthly stem diameter in mm. Supply local months and immutable reading IDs.
export function aggregate(observations: StemReading[], options: { weighting: Weighting }) {
  const weighting = options?.weighting;
  const hold = (
    reason: string,
    action: string,
    evidence: Iterable<string> = [],
    fields?: Iterable<string>,
  ) => ({
    rules: RULES,
    reason,
    groups: [],
    status: holdStatus(reason),
    checks: [action],
    evidence: [...new Set(evidence)].sort(),
    ...(fields ? { invalid_fields: [...fields].sort() } : {}),
  });
  if (weighting !== 'equal_per_plant' && weighting !== 'per_measurement')
    return hold('invalid_weighting', 'select_weighting');
  if (!Array.isArray(observations) || !observations.length)
    return hold('invalid_measurement', 'review_measurements', [], ['observations']);

  const fields = ['house', 'cycle', 'month', 'plant_id', 'method', 'method_version'] as const;
  const readings = new Map<string, StemReading>();
  const conflicts = new Set<string>();
  const invalid = new Set<string>();
  const malformed = new Set<string>();
  for (const row of observations) {
    if (!row || typeof row !== 'object' || Array.isArray(row)) {
      malformed.add('row');
      continue;
    }
    const errors = new Set<string>();
    for (const k of ['id', ...fields] as const) if (!text(row[k])) errors.add(k);
    if (row.unit !== 'mm') errors.add('unit');
    if (!Number.isFinite(row.stem_diameter) || row.stem_diameter < 0 || row.stem_diameter > 1e9)
      errors.add('stem_diameter');
    if (!errors.has('month') && !/^[1-9][0-9]{3}-(0[1-9]|1[0-2])$/.test(row.month)) errors.add('month');
    if (errors.size) {
      for (const field of errors) malformed.add(field);
      if (!errors.has('id')) invalid.add(row.id);
      continue;
    }
    const prior = readings.get(row.id);
    if (prior && (row.stem_diameter !== prior.stem_diameter || fields.some((k) => row[k] !== prior[k])))
      conflicts.add(row.id);
    readings.set(row.id, row);
  }
  if (malformed.size) return hold('invalid_measurement', 'review_measurements', invalid, malformed);
  if (conflicts.size) return hold('measurement_conflict', 'review_measurements', conflicts);

  // Stable addition order across implementations, independent of delivery order.
  const buckets = new Map<string, StemReading[]>();
  const protocols = new Map<string, string>();
  const methodsChanged = new Set<string>();
  const plantsChanged = new Set<string>();
  const scope = (row: StemReading) => JSON.stringify([row.house, row.cycle]);
  const affected = (scopes: Set<string>) =>
    [...readings.values()].filter((row) => scopes.has(scope(row))).map((row) => row.id);
  for (const id of [...readings.keys()].sort()) {
    const row = readings.get(id)!;
    const key = scope(row);
    const protocol = JSON.stringify([row.method, row.method_version]);
    if (protocols.has(key) && protocols.get(key) !== protocol) methodsChanged.add(key);
    protocols.set(key, protocol);
    const bucket = JSON.stringify([row.house, row.cycle, row.month]);
    if (!buckets.has(bucket)) buckets.set(bucket, []);
    buckets.get(bucket)!.push(row);
  }
  if (methodsChanged.size) return hold('method_changed', 'verify_method', affected(methodsChanged));

  const mean = (xs: number[]) => xs.reduce((s, x) => s + x, 0) / xs.length;
  const cohorts = new Map<string, string>();
  const groups = [];
  const equal = weighting === 'equal_per_plant';
  const ordered = [...buckets.values()].sort(([a], [b]) => {
    for (const k of ['house', 'cycle', 'month'] as const) if (a[k] !== b[k]) return a[k] < b[k] ? -1 : 1;
    return 0;
  });
  for (const rows of ordered) {
    const { house, cycle, month, method, method_version } = rows[0];
    const plants = new Map<string, number[]>();
    for (const row of rows) {
      if (!plants.has(row.plant_id)) plants.set(row.plant_id, []);
      plants.get(row.plant_id)!.push(row.stem_diameter);
    }
    const key = JSON.stringify([house, cycle]);
    const cohort = JSON.stringify([...plants.keys()].sort());
    if (cohorts.has(key) && cohorts.get(key) !== cohort) plantsChanged.add(key);
    cohorts.set(key, cohort);
    const values = equal ? [...plants.values()].map(mean) : rows.map((r) => r.stem_diameter);
    groups.push({
      house,
      cycle,
      month,
      method,
      method_version,
      plants: plants.size,
      readings: rows.length,
      mean_mm: mean(values),
      evidence: rows.map((r) => r.id),
    });
  }
  if (plantsChanged.size) return hold('plants_changed', 'verify_plants', affected(plantsChanged));
  return {
    rules: RULES,
    reason: 'aggregated',
    status: 'answered' as const,
    groups,
    definition: {
      metric: 'stem_diameter',
      unit: 'mm',
      observation_unit: 'measurement',
      aggregation_unit: equal ? 'plant' : 'measurement',
      weighting,
      population: 'fixed_sample',
    },
  };
}
