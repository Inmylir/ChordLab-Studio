import React, {useMemo, useState} from 'react';
import {Volume2} from 'lucide-react';
import {useChordPreview} from './chord-audio';
import {spelling} from './timeline';
import {guitarShapes, tuning} from './guitar';

const pitchNames = 'C C# D D# E F F# G G# A A# B'.split(' ');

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

function barreLabel({first,last,fret},t) {
  return t(`食指横按第 ${fret} 品 · ${6-first} 至 ${6-last} 弦`,
    `Index barre at fret ${fret} · strings ${6-first}–${6-last}`);
}

function Guitar({shape: {frets:shape, fingers, barre}, chord, t, pref}) {
  const frets = shape.filter(fret => fret > 0);
  const first = frets.length && Math.min(...frets) > 4 ? Math.min(...frets) : 1;
  const start = frets.length && Math.max(...frets) > first + 3 ? Math.min(...frets) : first;
  const lowest = Math.min(...shape.map((fret, string) => fret < 0 ? Infinity : tuning[string] + fret));
  const left = 42, step = 23;
  return <svg className="fingering-svg" viewBox="0 0 185 139" role="img"
    aria-label={t(`${chord.chord} 吉他指法`, `${chord.chord} guitar fingering`)}>
    <text className="fingering-muted" x="17" y="46">{start}fr</text>
    {[0,1,2,3,4].map(row => <line key={row} x1={left} x2={left+5*step} y1={29+row*20} y2={29+row*20}
      stroke="#696780" strokeWidth={row === 0 && start === 1 ? 3 : 1}/>)}
    {shape.map((_, string) => <line key={string} x1={left+string*step} x2={left+string*step} y1="29" y2="109" stroke="#696780"/>)}
    {barre && <g data-barre={barre.fret}>
      <title>{barreLabel(barre,t)}</title>
      <rect x={left+barre.first*step-8} y={31+(barre.fret-start)*20}
        width={(barre.last-barre.first)*step+16} height="16" rx="8" fill="#bca8fa"/>
    </g>}
    {shape.map((fret, string) => {
      const x = left + string * step, y = 39 + (fret - start) * 20;
      const midi = tuning[string] + fret, bass = midi === lowest, finger = fingers[string];
      return <g key={string} data-pitch={fret >= 0 ? midi : undefined}>
        {fret < 0 ? <text x={x} y="22">×</text> : fret === 0 ?
          <circle cx={x} cy="17" r="4" fill="none" stroke={bass ? '#f6c482' : '#c7b5ff'} strokeWidth="2"/> : <>
            <circle cx={x} cy={y} r="8" fill={bass ? '#f6c482' : barre && finger===1 ? '#bca8fa' : '#c7b5ff'}/>
            <text className="fingering-number" x={x} y={y+3}>{finger}</text>
          </>}
        <text className="fingering-muted" x={x} y="125">{fret < 0 ? stringNames[string] : spelling(pitchNames[midi % 12], pref)}</text>
      </g>;
    })}
  </svg>;
}

function pianoShapes(tones, bass) {
  const low = 48 + bass;
  const right = tones.filter(pitch => pitch !== bass).map(pitch => low + (pitch - bass + 12) % 12).sort((a,b) => a-b);
  return [{key: 'close', low, right},
    ...(right.length > 1 ? [{key: 'spread', low, right: [...right.slice(1), right[0] + 12]}] : []),
    {key: 'high', low, right: right.map(pitch => pitch + 12)}];
}

function Piano({shape: {low, right}, chord, t, pref}) {
  const labels = new Map([[low, 'L5'], ...right.map((pitch, index) => [pitch, `R${fingers[right.length][index]}`])]);
  const octaves = Math.max(2, Math.floor((Math.max(low, ...right) - 48) / 12) + 1);
  const repeat = keys => Array.from({length: octaves}, (_, index) => keys.map(pitch => pitch + 12 * index)).flat();
  const whites = repeat([0, 2, 4, 5, 7, 9, 11]);
  const blacks = repeat([1, 3, 6, 8, 10]);
  return <svg className="fingering-svg" viewBox={`0 0 ${whites.length * 14} 97`} role="img"
    aria-label={t(`${chord.chord} 钢琴指法`, `${chord.chord} piano fingering`)}>
    {[whites, blacks].flatMap((keys, layer) => keys.map((pitch, index) => {
      const x = layer ? whites.findIndex(white => white > pitch) * 14 - 4 : index * 14;
      const note = 48 + pitch, finger = labels.get(note);
      const color = note === low ? '#f6c482' : finger ? '#bca8fa' : layer ? '#292737' : '#dcd8e8';
      return <g key={pitch} data-pitch={finger ? note : undefined}>
        <rect x={x} y="2" width={layer ? 8 : 14} height={layer ? 43 : 75} fill={color} stroke="#373244"/>
        {finger && <>
          <text className="fingering-number" x={x + (layer ? 4 : 7)} y={layer ? 39 : 69}>{finger}</text>
          <text className="fingering-muted" x={x + (layer ? 4 : 7)} y={layer ? 56 : 91}>{spelling(pitchNames[pitch % 12], pref)}</text>
        </>}
      </g>;
    }))}
  </svg>;
}

function chordVoicing(symbol, instrument, guitarChoice, pianoChoice) {
  const {tones, bass} = chordPitches(symbol || 'N');
  if (bass < 0 || !tones.length) return null;
  const guitar = instrument === 'guitar' ? guitarShapes(tones, bass) : [];
  const piano = pianoShapes(tones, bass);
  const guitarIndex = guitarChoice < guitar.length ? guitarChoice : 0;
  const pianoShape = piano.find(option => option.key === pianoChoice) || piano[0];
  const frets = guitar[guitarIndex]?.frets;
  const shape = instrument === 'piano' ? pianoShape : piano[0];
  const pitches = frets ? frets.flatMap((fret, string) => fret < 0 ? [] : [tuning[string] + fret]) : [shape.low, ...shape.right];
  return {guitar, guitarIndex, frets, piano, pianoShape, pitches};
}

export function useFingering(symbol, volume) {
  const [instrument, setInstrument] = useState('guitar');
  const [guitarChoice, setGuitarChoice] = useState(0), [pianoChoice, setPianoChoice] = useState('close');
  const {play, failed} = useChordPreview(volume);
  const voicing = useMemo(() => chordVoicing(symbol, instrument, guitarChoice, pianoChoice), [symbol, instrument, guitarChoice, pianoChoice]);
  function playChord(target) {
    const selected = target === symbol ? voicing : chordVoicing(target, instrument, guitarChoice, pianoChoice);
    if (selected) play(selected.pitches, instrument);
  }
  return {instrument, setInstrument, setGuitarChoice, setPianoChoice, voicing, playChord, failed};
}

export function Fingering({chord, t, pref, fingering}) {
  const {instrument, setInstrument, setGuitarChoice, setPianoChoice, voicing, playChord, failed} = fingering;
  if (!voicing) return null;
  const {guitar, guitarIndex, frets, piano, pianoShape} = voicing;
  const pianoLabels = {close: t('紧凑排列','Close voicing'), spread: t('展开排列','Open voicing'), high: t('右手高八度','Right hand up an octave')};
  return <section className="fingering">
    <label>{t('和弦指法','Chord fingering')}<select aria-label={t('指法乐器','Fingering instrument')} value={instrument} onChange={e=>setInstrument(e.target.value)}>
      <option value="guitar">{t('吉他','Guitar')}</option><option value="piano">{t('钢琴','Piano')}</option>
    </select></label>
    {instrument === 'piano' && <label>{t('指法方案','Voicing')}<select aria-label={t('指法方案','Voicing')} value={pianoShape.key} onChange={e=>setPianoChoice(e.target.value)}>
      {piano.map(option => <option key={option.key} value={option.key}>{pianoLabels[option.key]}</option>)}
    </select></label>}
    {instrument === 'guitar' && guitar.length > 0 && <label>{t('指法方案','Voicing')}<select aria-label={t('指法方案','Voicing')} value={guitarIndex} onChange={e=>setGuitarChoice(Number(e.target.value))}>
      {guitar.map((option,index) => <option key={option.frets.join(',')} value={index}>
        {index+1}. {option.barre
          ? t(`${option.position} 品横按 · ${6-option.barre.first}–${6-option.barre.last} 弦`,
              `Barre ${option.position} · ${6-option.barre.first}–${6-option.barre.last}`)
          : option.position ? t(`第 ${option.position} 品起`, `Fret ${option.position}+`) : t('仅空弦','Open strings')}
        {option.open && t(' · 含空弦',' · Open strings')}</option>)}
    </select></label>}
    {instrument === 'piano' ? <Piano shape={pianoShape} {...{chord,t,pref}}/> : frets ? <Guitar shape={guitar[guitarIndex]} {...{chord,t,pref}}/> :
      <p>{t('暂无完整的四指按法。吉他试听使用和弦构成音。','No complete four-finger shape found. Guitar preview uses the chord tones.')}</p>}
    {instrument === 'guitar' && guitar[guitarIndex]?.barre && <p className="barre-help">
      {barreLabel(guitar[guitarIndex].barre,t)}
    </p>}
    {(instrument === 'piano' || frets) && <p>{instrument === 'piano'
      ? t('L 左手 · R 右手 · 金色为低音','L left hand · R right hand · Gold bass')
      : t('标准调弦 · ○ 空弦 · × 闷弦 · 金色为低音','Standard tuning · ○ Open · × Mute · Gold bass')}</p>}
    <button className="secondary chord-preview" type="button" onClick={() => playChord(chord.chord)}>
      <Volume2 size={16} aria-hidden="true"/>{t('试听和弦','Preview chord')}
    </button>
    {failed && <p className="preview-error" role="status">{t('无法启动和弦试听。','Could not start chord preview.')}</p>}
  </section>;
}
