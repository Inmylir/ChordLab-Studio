import React, {useMemo, useState} from 'react';
import {spelling} from './timeline';

const pitchNames = 'C C# D D# E F F# G G# A A# B'.split(' ');
const tuning = [40, 45, 50, 55, 59, 64];
const stringNames = ['E', 'A', 'D', 'G', 'B', 'E'];
const fingers = [[], [1], [1, 3], [1, 2, 4], [1, 2, 3, 5], [1, 2, 3, 4, 5]];
const intervals = {
  '': [0,4,7], m:[0,3,7], '7':[0,4,7,10], maj7:[0,4,7,11], m7:[0,3,7,10], dim:[0,3,6], aug:[0,4,8],
  sus2:[0,2,7], sus4:[0,5,7], '6':[0,4,7,9], m6:[0,3,7,9], m7b5:[0,3,6,10], dim7:[0,3,6,9],
  '9':[0,4,7,10,2], maj9:[0,4,7,11,2], m9:[0,3,7,10,2], add9:[0,4,7,2], mMaj7:[0,3,7,11],
};

function chordPitches(symbol) {
  const parts = /^([A-G][#b]?)([^/]*)(?:\/([A-G][#b]?))?$/.exec(symbol);
  if (!parts || !Object.hasOwn(intervals, parts[2])) return {tones: [], bass: -1};
  const pitch = note => (pitchNames.indexOf(note[0]) + 12 + (note[1] === '#' ? 1 : note[1] === 'b' ? -1 : 0)) % 12;
  const root = pitch(parts[1]);
  return {tones: intervals[parts[2]].map(semitones => (root + semitones) % 12), bass: pitch(parts[3] || parts[1])};
}

export function guitarShape(tones, bass) {
  if (!tones.length) return null;
  const needed = tones.reduce((mask, pitch) => mask | 1 << pitch, 0);
  const allowed = needed | 1 << bass;
  let result = null, best = Infinity;
  const shape = [];
  for (let first = 1; first <= 12; first++) {
    const options = tuning.map(open => [-1, 0, first, first + 1, first + 2, first + 3]
      .filter(fret => fret === -1 || (allowed & (1 << ((open + fret) % 12)))));
    function choose(string, mask, lowest, fretted, count, cost, skipped) {
      if (fretted > 4 || cost >= best) return;
      if (string === tuning.length) {
        if ((mask & needed) !== needed || lowest % 12 !== bass) return;
        const score = cost + (6 - count) * 2;
        if (score < best) {best = score; result = [...shape];}
        return;
      }
      for (const fret of options[string]) {
        shape[string] = fret;
        if (fret === -1) choose(string + 1, mask, lowest, fretted, count, cost, skipped + (count > 0));
        else {
          const midi = tuning[string] + fret;
          choose(string + 1, mask | (1 << (midi % 12)), Math.min(lowest, midi),
                 fretted + (fret > 0), count + 1, cost + fret * .29 + skipped * 3, 0);
        }
      }
    }
    choose(0, 0, Infinity, 0, 0, 0, 0);
  }
  return result;
}

function Guitar({shape, chord, t, pref}) {
  const frets = shape.filter(fret => fret > 0);
  const first = frets.length && Math.min(...frets) > 4 ? Math.min(...frets) : 1;
  const start = frets.length && Math.max(...frets) > first + 3 ? Math.min(...frets) : first;
  const stopped = shape.map((fret, string) => ({fret, string})).filter(item => item.fret > 0)
    .sort((a, b) => a.fret - b.fret || a.string - b.string);
  const lowest = Math.min(...shape.map((fret, string) => fret < 0 ? Infinity : tuning[string] + fret));
  const left = 42, step = 23;
  return <svg className="fingering-svg" viewBox="0 0 185 139" role="img"
    aria-label={t(`${chord.chord} 吉他指法`, `${chord.chord} guitar fingering`)}>
    <text className="fingering-muted" x="5" y="46">{start}fr</text>
    {[0,1,2,3,4].map(row => <line key={row} x1={left} x2={left+5*step} y1={29+row*20} y2={29+row*20}
      stroke="#696780" strokeWidth={row === 0 && start === 1 ? 3 : 1}/>)}
    {shape.map((fret, string) => {
      const x = left + string * step, y = 39 + (fret - start) * 20;
      const midi = tuning[string] + fret, bass = midi === lowest, finger = stopped.findIndex(item => item.string === string) + 1;
      return <g key={string}>
        <line x1={x} x2={x} y1="29" y2="109" stroke="#696780"/>
        {fret < 0 ? <text x={x} y="22">×</text> : fret === 0 ?
          <circle cx={x} cy="17" r="4" fill="none" stroke={bass ? '#f6c482' : '#c7b5ff'} strokeWidth="2"/> : <>
            <circle cx={x} cy={y} r="8" fill={bass ? '#f6c482' : '#c7b5ff'}/>
            <text className="fingering-number" x={x} y={y+3}>{finger}</text>
          </>}
        <text className="fingering-muted" x={x} y="125">{fret < 0 ? stringNames[string] : spelling(pitchNames[midi % 12], pref)}</text>
      </g>;
    })}
  </svg>;
}

function Piano({tones, bass, chord, t, pref}) {
  const low = 48 + bass;
  const right = tones.filter(pitch => pitch !== bass).map(pitch => low + (pitch - bass + 12) % 12).sort((a,b) => a-b);
  const labels = new Map([[low, 'L5'], ...right.map((pitch, index) => [pitch, `R${fingers[right.length][index]}`])]);
  const whites = [0, 2, 4, 5, 7, 9, 11, 12, 14, 16, 17, 19, 21, 23];
  const blacks = [1, 3, 6, 8, 10, 13, 15, 18, 20, 22];
  return <svg className="fingering-svg" viewBox="0 0 196 97" role="img"
    aria-label={t(`${chord.chord} 钢琴指法`, `${chord.chord} piano fingering`)}>
    {[whites, blacks].flatMap((keys, layer) => keys.map((pitch, index) => {
      const x = layer ? whites.findIndex(white => white > pitch) * 14 - 4 : index * 14;
      const note = 48 + pitch, finger = labels.get(note);
      const color = note === low ? '#f6c482' : finger ? '#bca8fa' : layer ? '#292737' : '#dcd8e8';
      return <g key={pitch}>
        <rect x={x} y="2" width={layer ? 8 : 14} height={layer ? 43 : 75} fill={color} stroke="#373244"/>
        {finger && <>
          <text className="fingering-number" x={x + (layer ? 4 : 7)} y={layer ? 39 : 69}>{finger}</text>
          <text className="fingering-muted" x={x + (layer ? 4 : 7)} y={layer ? 56 : 91}>{spelling(pitchNames[pitch % 12], pref)}</text>
        </>}
      </g>;
    }))}
  </svg>;
}

export function Fingering({chord, t, pref}) {
  const [instrument, setInstrument] = useState('guitar');
  const {tones, bass} = useMemo(() => chordPitches(chord?.chord || 'N'), [chord?.chord]);
  const shape = useMemo(() => instrument === 'guitar' && bass >= 0 ? guitarShape(tones, bass) : null, [instrument, tones, bass]);
  if (bass < 0 || !tones.length) return null;
  return <section className="fingering">
    <label>{t('和弦指法','Chord fingering')}<select aria-label={t('指法乐器','Fingering instrument')} value={instrument} onChange={e=>setInstrument(e.target.value)}>
      <option value="guitar">{t('吉他','Guitar')}</option><option value="piano">{t('钢琴','Piano')}</option>
    </select></label>
    {instrument === 'piano' ? <Piano {...{tones,bass,chord,t,pref}}/> : shape ? <Guitar {...{shape,chord,t,pref}}/> :
      <p>{t('这个和弦暂无完整的四指按法。可切到钢琴查看构成音。','No complete four-finger shape found. Switch to piano to view its notes.')}</p>}
    {(instrument === 'piano' || shape) && <p>{instrument === 'piano'
      ? t('L 左手 · R 右手 · 金色为低音','L left hand · R right hand · Gold bass')
      : t('标准调弦 · ○ 空弦 · × 闷弦 · 金色为低音','Standard tuning · ○ Open · × Mute · Gold bass')}</p>}
  </section>;
}
