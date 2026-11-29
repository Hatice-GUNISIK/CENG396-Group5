const channels = ['BASE', 'FLOOR_1', 'FLOOR_2', 'FLOOR_3', 'roof_accel_x'];
const colors = ['#f4bf75', '#70c6ff', '#be9afa', '#72dcc5', '#ff9ba5'];

function parseJSONL(text) {
  return text.split(/\r?\n/).flatMap((line, index) => {
    if (!line.trim()) return [];
    try {
      return [JSON.parse(line)];
    } catch {
      throw new Error(`Satır ${index + 1} geçerli JSON değil.`);
    }
  });
}

function prepareTrials(records) {
  const trials = new Map();
  records.forEach((sample, index) => {
    const channelIndex = channels.indexOf(sample?.channel);
    const unit = channelIndex === 4 ? 'm/s2' : 'mm';
    const quantity = channelIndex === 4 ? 'acceleration' : 'displacement';
    if (sample?.type !== 'sample' || sample.schema_version !== 1 || channelIndex < 0 ||
        sample.unit !== unit || sample.quantity !== quantity) return;
    if (typeof sample.trial_id !== 'string' || !sample.trial_id.trim()) {
      throw new Error(`Örnek ${index + 1} için deneme kimliği eksik.`);
    }
    if (!trials.has(sample.trial_id)) {
      trials.set(sample.trial_id, {series: channels.map(() => []), unsynced: 0, invalid: 0, end: 0});
    }
    const trial = trials.get(sample.trial_id);
    if (sample.synchronized !== true || !Number.isFinite(sample.trial_t_ms) || sample.trial_t_ms < 0) {
      trial.unsynced++;
      return;
    }
    const value = sample.valid === true && Number.isFinite(sample.value) ? sample.value : null;
    if (value === null) trial.invalid++;
    trial.series[channelIndex].push({time: sample.trial_t_ms, value});
    trial.end = Math.max(trial.end, sample.trial_t_ms);
  });
  for (const trial of trials.values()) {
    for (const series of trial.series) series.sort((a, b) => a.time - b.time);
  }
  if (!trials.size) throw new Error('Desteklenen normalize M4 örneği bulunamadı.');
  return trials;
}

function demoRecords() {
  return ['Kontrol kapalı', 'Kontrol açık'].flatMap((trial_id, mode) =>
    Array.from({length: 241}, (_, sequence) => channels.map((channel, index) => {
      const seconds = sequence / 20;
      const base = 8 * Math.sin(seconds * 5) * Math.sin(seconds * Math.PI / 12);
      const values = [base, base * .8, base * 1.1, base * 1.4, -base * .07];
      const valid = !(index === 2 && sequence >= 74 && sequence <= 81);
      return {schema_version: 1, type: 'sample', source: 'local_demo', trial_id,
        sequence, channel, origin: 'synthetic', source_t_ms: sequence * 50,
        timing_basis: 'synthetic', trial_t_ms: sequence * 50, clock_map_id: 'demo_identity',
        synchronized: true, quantity: index === 4 ? 'acceleration' : 'displacement',
        unit: index === 4 ? 'm/s2' : 'mm',
        reference_frame: index === 4 ? 'configured_sensor_x' : 'fixed_support_trial_zero',
        value: valid ? values[index] * (mode && index ? .42 : 1) : null,
        valid, confidence: null, reason: valid ? 'ok' : 'synthetic_dropout'};
    })).flat()
  );
}

function lastAt(series, time) {
  let low = 0;
  let high = series.length;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (series[middle].time <= time) low = middle + 1;
    else high = middle;
  }
  return series[low - 1]?.value ?? null;
}

function summarize(series) {
  let count = 0;
  let peak = 0;
  let norm = 0;
  for (const {value} of series) {
    if (value === null) continue;
    count++;
    peak = Math.max(peak, Math.abs(value));
    norm = Math.hypot(norm, value);
  }
  return count ? [peak, norm / Math.sqrt(count)] : null;
}

function importRecording(text) {
  const records = parseJSONL(text);
  const frames = records.filter(record => record?.type === 'measurement' && Array.isArray(record.markers));
  if (!frames.length) {
    const samples = records.filter(record => record?.type === 'sample');
    const synthetic = samples.length > 0 && samples.every(sample =>
      sample.origin === 'synthetic' ||
      (sample.origin === 'replay' && sample.recorded_origin === 'synthetic')
    );
    return {records, label: synthetic ? 'Sentetik normalize M4 kaydı' : 'Normalize M4 kaydı'};
  }
  if (records.some(record => record?.type === 'sample')) {
    throw new Error('M3 kamera çerçevelerini ve normalize M4 örneklerini ayrı yükleyin.');
  }
  const clocks = new Map();
  for (const frame of frames) {
    const {trial_id, source, timing_basis, t_ms, frame_id, schema_version} = frame;
    if (schema_version !== 1 || ![trial_id, source, timing_basis].every(value =>
      typeof value === 'string' && value.trim()) || !Number.isFinite(t_ms) || t_ms < 0 ||
      !Number.isInteger(frame_id) || frame_id < 0) {
      throw new Error('M3 çerçevesinde sürüm, kaynak, deneme veya zaman alanı geçersiz.');
    }
    const clock = clocks.get(trial_id);
    if (clock && (clock.source !== source || clock.basis !== timing_basis)) {
      throw new Error('Aynı M3 denemesinde birden fazla kamera saati var.');
    }
    clocks.set(trial_id, {source, basis: timing_basis, start: Math.min(clock?.start ?? t_ms, t_ms)});
  }
  const samples = frames.flatMap(frame => {
    const clock = clocks.get(frame.trial_id);
    return channels.slice(0, 4).map(channel => {
      const marker = frame.markers.find(item => item?.name === channel);
      const valid = marker?.valid === true && Number.isFinite(marker.x_mm);
      return {schema_version: 1, type: 'sample', source: frame.source, trial_id: frame.trial_id,
        sequence: frame.frame_id, channel,
        origin: clock.basis === 'synthetic' ? 'synthetic' : 'replay',
        ...(clock.basis === 'synthetic' ? {} : {recorded_origin: 'live'}),
        source_t_ms: frame.t_ms, timing_basis: clock.basis, trial_t_ms: frame.t_ms - clock.start,
        clock_map_id: 'm3_only_relative', synchronized: true,
        quantity: 'displacement', unit: 'mm', reference_frame: 'fixed_support_trial_zero',
        value: valid ? marker.x_mm : null, valid,
        confidence: valid ? marker.confidence ?? null : null,
        reason: marker?.reason || (valid ? 'ok' : 'missing')};
    });
  });
  const label = frames.every(frame => frame.timing_basis === 'synthetic') ?
    'Sentetik M3 kaydı · kamera saati' : 'M3 kaydı · yalnızca kamera saati';
  return {records: samples, label};
}
