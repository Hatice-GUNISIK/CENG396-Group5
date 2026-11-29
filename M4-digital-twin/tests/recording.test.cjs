const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');

const root = path.resolve(__dirname, '..');
const fixture = readFileSync(path.join(root, 'examples/cv_mock.jsonl'), 'utf8');
const browser = createContext();
runInContext(readFileSync(path.join(root, 'dashboard/data.js'), 'utf8'), browser);

const { importRecording, prepareTrials, lastAt, summarize, demoRecords } = runInContext(
  '({ importRecording, prepareTrials, lastAt, summarize, demoRecords })', browser
);

test('M3 kaydında çatı kaybolur ve geri gelir', () => {
  const { records, label } = importRecording(fixture);
  const trial = prepareTrials(records).get('m4_mock_01');
  assert.match(label, /Sentetik M3/);
  assert.equal(trial.end, 500);
  assert.equal(trial.invalid, 3);
  assert.equal(lastAt(trial.series[3], 100), 8);
  assert.equal(lastAt(trial.series[3], 400), null);
  assert.equal(lastAt(trial.series[3], 500), 8);
  assert.equal(summarize(trial.series[0])[0], 10);
  assert.equal(summarize(trial.series[3])[0], 8);
  assert.equal(summarize(trial.series[3])[1], Math.hypot(8, 8) / Math.sqrt(3));
  assert.equal(summarize(trial.series[4]), null);
});

test('normalize M4 JSONL kayıtları ve demo denemeleri okunur', () => {
  const text = demoRecords().map(record => JSON.stringify(record)).join('\n');
  const { records } = importRecording(text);
  const trials = prepareTrials(records);
  assert.equal(trials.size, 2);
  const off = trials.get('Kontrol kapalı');
  const on = trials.get('Kontrol açık');
  assert.equal(summarize(off.series[0])[1], summarize(on.series[0])[1]);
  assert.ok(summarize(on.series[3])[1] < summarize(off.series[3])[1]);
});

test('hatalı JSON ve aynı M3 denemesinde farklı kaynak reddedilir', () => {
  assert.throws(() => importRecording(fixture + '{'), /Satır 7/);
  const alternate = { ...JSON.parse(fixture.split('\n')[0]), source: 'another_camera' };
  assert.throws(() => importRecording(fixture + JSON.stringify(alternate)), /kamera saati/);
});

test('the repository normalized fixture includes camera and roof IMU samples', () => {
  const text = readFileSync(path.join(root, 'examples/normalized_mock.jsonl'), 'utf8');
  const { records } = importRecording(text);
  const trial = prepareTrials(records).get('m4_mock_01');
  assert.equal(records.length, 30);
  assert.equal(trial.invalid, 3);
  assert.equal(lastAt(trial.series[4], 100), 0.2);
});

test('synthetic origin is visible for normalized files and their replays', () => {
  const text = readFileSync(path.join(root, 'examples/normalized_mock.jsonl'), 'utf8');
  assert.equal(importRecording(text).label, 'Sentetik normalize M4 kaydı');

  const sample = JSON.parse(text.split('\n')[0]);
  const replay = { ...sample, origin: 'replay', recorded_origin: 'synthetic' };
  assert.equal(importRecording(JSON.stringify(replay)).label, 'Sentetik normalize M4 kaydı');

  const live = { ...sample, origin: 'live' };
  const mixed = [replay, live].map(record => JSON.stringify(record)).join('\n');
  assert.equal(importRecording(mixed).label, 'Normalize M4 kaydı');
});
