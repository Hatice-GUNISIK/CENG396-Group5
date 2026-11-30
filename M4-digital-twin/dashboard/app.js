const $ = id => document.getElementById(id);
const channelLabels = ['Taban', 'Kat 1', 'Kat 2', 'Kat 3', 'Çatı ivmesi'];
const seek = $('seek');
const selector = $('trial');
const play = $('play');
const format = new Intl.NumberFormat('tr-TR', {maximumFractionDigits: 2});
let trials;
let trial;
let cursor = 0;
let animation = null;
let previousFrame = null;
let dataset = 'Sentetik demo';
let loadRequest = 0;

function canvas(id) {
  const element = $(id);
  const width = element.clientWidth;
  const height = element.clientHeight;
  const ratio = window.devicePixelRatio || 1;
  element.width = Math.round(width * ratio);
  element.height = Math.round(height * ratio);
  const context = element.getContext('2d');
  context.scale(ratio, ratio);
  return {context, width, height};
}

function line(context, x1, y1, x2, y2, color, width = 1) {
  context.strokeStyle = color;
  context.lineWidth = width;
  context.beginPath();
  context.moveTo(x1, y1);
  context.lineTo(x2, y2);
  context.stroke();
}

function drawBuilding() {
  const {context, width, height} = canvas('building');
  const center = width / 2;
  const span = width * .38;
  const values = trial.series.slice(0, 4).map(series => lastAt(series, cursor));
  const scale = Math.min(3, width / 105);
  const points = values.map((value, i) => ({
    x: value === null ? null : center + Math.max(-width / 4, Math.min(width / 4, value * scale)),
    y: height - 48 - i * (height - 84) / 3
  }));
  line(context, center, 14, center, height - 34, '#405659');
  line(context, center - span, height - 24, center + span, height - 24, '#617574', 3);
  points.forEach(({x, y}, i) => {
    if (x === null) return;
    const previous = points[i - 1];
    if (previous && previous.x !== null) {
      for (const offset of [-span / 2, span / 2]) {
        line(context, previous.x + offset, previous.y, x + offset, y, '#96aaa9', 2);
      }
    }
    line(context, x - span / 2, y, x + span / 2, y, colors[i], 5);
  });
  $('positions').textContent = values.map((value, i) =>
    `${channelLabels[i]}: ${value === null ? '—' : format.format(value) + ' mm'}`
  ).join(' · ');
}

function drawChart(id, indexes) {
  const {context, width, height} = canvas(id);
  const left = 62;
  const right = Math.max(left + 1, width - 13);
  const middle = height / 2;
  const half = middle - 18;
  const extent = Math.max(.01, ...indexes.map(i => trial.peaks[i]?.[0] ?? 0));
  const timeX = time => left + (right - left) * time / Math.max(1, trial.end);
  context.font = '11px system-ui';
  context.fillStyle = '#a9bfbd';
  for (const tick of [-1, 0, 1]) {
    const y = middle - tick * half;
    line(context, left, y, right, y, '#304548');
    context.fillText(format.format(tick * extent), 3, y + 4, left - 8);
  }
  context.fillText('0 sn', left, height - 2);
  context.textAlign = 'right';
  context.fillText(format.format(trial.end / 1000) + ' sn', right, height - 2);
  indexes.forEach(i => {
    let previous = null;
    for (const {time, value} of trial.series[i]) {
      if (time > cursor) break;
      if (value === null) {
        previous = null;
        continue;
      }
      const x = timeX(time);
      const y = middle - value / extent * half;
      if (previous) line(context, previous.x, previous.y, x, y, colors[i], 1.5);
      else {
        context.fillStyle = colors[i];
        context.fillRect(x - 1, y - 1, 3, 3);
      }
      previous = {x, y};
    }
  });
  line(context, timeX(cursor), 7, timeX(cursor), height - 14, '#d1dedc');
}

function render() {
  seek.value = Math.ceil(cursor);
  $('time').textContent = format.format(cursor / 1000) + ' sn';
  drawBuilding();
  drawChart('displacement', [0, 1, 2, 3]);
  drawChart('acceleration', [4]);
}

function stop() {
  if (animation !== null) cancelAnimationFrame(animation);
  animation = null;
  previousFrame = null;
  play.textContent = 'Oynat';
}

function frame(now) {
  if (previousFrame !== null) cursor = Math.min(trial.end, cursor + now - previousFrame);
  previousFrame = now;
  render();
  if (cursor >= trial.end) stop();
  else animation = requestAnimationFrame(frame);
}

function selectTrial() {
  stop();
  trial = trials.get(selector.value);
  cursor = 0;
  seek.max = Math.ceil(trial.end);
  seek.disabled = play.disabled = trial.end <= 0;
  const missing = channelLabels.filter((_, i) => trial.peaks[i] === null);
  const quality = missing.length ? `geçerli veri yok (${missing.join(', ')})` : 'tüm kanallarda geçerli veri var';
  $('status').textContent = `${dataset} · ${trial.invalid} geçersiz · ${trial.unsynced} senkron dışı · ${quality}`;
  render();
}

function setRecords(records, label) {
  const prepared = prepareTrials(records);
  for (const entry of prepared.values()) entry.peaks = entry.series.map(summarize);
  trials = prepared;
  dataset = label;
  selector.replaceChildren(...Array.from(trials.keys(), id => new Option(id, id)));
  const table = $('metrics');
  table.replaceChildren();
  for (const [id, entry] of trials) {
    const row = table.insertRow();
    row.insertCell().textContent = id;
    for (const i of [0, 3, 4]) {
      row.insertCell().textContent = entry.peaks[i]?.map(value => format.format(value)).join(' / ') ?? '—';
    }
  }
  selectTrial();
}

play.addEventListener('click', () => {
  if (animation !== null) {
    stop();
    return;
  }
  if (cursor >= trial.end) cursor = 0;
  play.textContent = 'Duraklat';
  animation = requestAnimationFrame(frame);
});
seek.addEventListener('input', () => {
  cursor = Math.min(trial.end, Number(seek.value));
  previousFrame = null;
  render();
});
selector.addEventListener('change', selectTrial);
$('file').addEventListener('change', async event => {
  const file = event.target.files[0];
  const request = ++loadRequest;
  if (!file) return;
  try {
    const {records, label} = importRecording(await file.text());
    if (request === loadRequest) setRecords(records, `${file.name} · ${label}`);
  } catch (error) {
    if (request === loadRequest) $('status').textContent = `${error.message} Önceki kayıt açık.`;
  } finally {
    if (request === loadRequest) event.target.value = '';
  }
});
window.addEventListener('resize', render);
for (const [id, labels, offset] of [
  ['displacementLegend', channelLabels.slice(0, 4), 0],
  ['accelerationLegend', channelLabels.slice(4), 4]
]) {
  labels.forEach((label, i) => {
    const span = document.createElement('span');
    span.style.color = colors[i + offset];
    span.textContent = `● ${label}  `;
    $(id).append(span);
  });
}
setRecords(demoRecords(), 'Sentetik demo');
