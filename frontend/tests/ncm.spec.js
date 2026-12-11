import {test, expect} from '@playwright/test';
import {statSync, writeFileSync} from 'node:fs';

test('uploads NCM and analyzes its original audio on the shared timeline', async ({page, baseURL, browserName}, info) => {
  const sample = process.env.CHORDLAB_E2E_NCM;
  test.skip(!sample, 'Set CHORDLAB_E2E_NCM to a local NCM recording with chords, notes and a clear beat.');
  const parts = [];
  page.on('response', response => {
    if (response.request().method() === 'PUT' && response.url().includes('/parts/') && response.status() === 204) {
      parts.push(response.url().split('/').at(-1));
    }
  });
  await page.goto('/');
  const input = page.locator('input[type="file"]');
  await expect(input).toHaveAttribute('accept', /\.ncm/);
  await input.setInputFiles(sample);
  await page.getByRole('button', {name:'开始分析'}).click();
  const timeline = page.getByLabel('波形与和弦时间轴');
  const failed = page.locator('.job-progress .error-text');
  await expect(timeline.or(failed)).toBeVisible({timeout:130000});
  await expect(failed).toHaveCount(0);
  await expect(timeline).toBeVisible();
  await expect(page.getByLabel('MIDI 钢琴卷帘')).toBeVisible();
  expect(parts).toHaveLength(Math.ceil(statSync(sample).size / (4 * 1024 * 1024)));

  const id = new URL(page.url()).hash.split('/')[1];
  const endpoint = `/api/v1/analysis/${id}`;
  const get = async path => {
    const response = await page.request.get(endpoint + path);
    expect(response.ok()).toBe(true);
    return response.json();
  };
  const [analysis, waveform, chords, notes] = await Promise.all([get(''), get('/waveform'), get('/chords'), get('/notes')]);
  expect(analysis.state).toBe('complete');
  expect(analysis.midi_state).toBe('completed');
  expect(analysis.duration).toBeGreaterThan(0.25);
  expect(analysis.rhythm.bpm).toBeGreaterThan(0);
  expect(waveform.peaks.some(([min, max]) => min < 0 && max > 0)).toBe(true);
  expect(chords.items.some(segment => segment.chord !== 'N')).toBe(true);
  expect(chords.items.at(-1).end).toBeCloseTo(analysis.duration, 3);
  expect(notes.items.length).toBeGreaterThan(0);
  const range = await page.request.get(endpoint + '/audio', {headers:{Range:'bytes=0-2047'}});
  expect(range.status()).toBe(206);
  expect((await range.body()).length).toBe(2048);

  const exported = await page.request.post(endpoint + '/export', {
    headers:{Origin:new URL(baseURL).origin}, data:{format:'mid', midi:'transcription'},
  });
  expect(exported.status()).toBe(201);
  const download = await page.request.get((await exported.json()).url);
  expect(download.ok()).toBe(true);
  const midi = await download.body();
  expect(midi.subarray(0, 4).toString()).toBe('MThd');
  expect(midi.readUInt16BE(8)).toBe(1);
  const midiPath = info.outputPath('transcription.mid');
  writeFileSync(midiPath, midi);
  await info.attach('transcription', {path:midiPath, contentType:'audio/midi'});
  if (browserName === 'webkit' && process.platform === 'win32') {
    info.annotations.push({type:'playback limitation', description:'Windows WebKit native media omits the session cookie in this environment. See docs/PERFORMANCE.md.'});
  } else {
    await page.getByRole('button', {name:'播放', exact:true}).click();
    await expect.poll(() => page.locator('audio').evaluate(audio => audio.currentTime)).toBeGreaterThan(0.05);
  }
  console.log(JSON.stringify({duration:analysis.duration, bpm:analysis.rhythm.bpm,
    model:analysis.models.chord, chunks:parts.length, waveformPoints:waveform.peaks.length,
    chords:chords.items.length, notes:notes.items.length, midiBytes:midi.length}));
});
