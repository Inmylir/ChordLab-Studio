import { readFileSync } from 'node:fs';
import chordino from '@audio/mir-chordino';
import chromagram from '@audio/mir-nnls-chroma';

const raw = readFileSync(process.argv[2]);
const fs = raw.readUInt32LE(24);
let offset = 12;
while (offset + 8 <= raw.length && raw.toString('ascii', offset, offset + 4) !== 'data') {
  const size = raw.readUInt32LE(offset + 4);
  offset += 8 + size + size % 2;
}
const size = raw.readUInt32LE(offset + 4);
const samples = new Float32Array(size / 2);
for (let i = 0; i < samples.length; i++) samples[i] = raw.readInt16LE(offset + 8 + i * 2) / 32768;
const names = 'C C# D D# E F F# G G# A A# B'.split(' ');
const degrees = '1 b2 2 b3 3 4 b5 5 b6 6 b7 7'.split(' ');
const chords = chordino(chromagram(samples, {fs}), {end: samples.length / fs});
const lab = chords.map(c => {
  if (c.label === 'N') return [c.time, c.time + c.duration, 'N'];
  const distance = (c.bass - c.root + 12) % 12;
  const label = names[c.root] + ':' + c.quality + (distance ? '/' + degrees[distance] : '');
  return [c.time, c.time + c.duration, label];
});
process.stdout.write(JSON.stringify(lab));
