import React, {useEffect, useLayoutEffect, useRef, useState} from 'react';

export const noteNames = 'C C♯ D D♯ E F F♯ G G♯ A A♯ B'.split(' ');
const hues = [267, 221, 195, 174, 151, 110, 85, 51, 26, 355, 327, 290];
const natural = 'C C# D D# E F F# G G# A A# B'.split(' ');
export const chordColor = chord => chord?.root ? hues[natural.indexOf(chord.root)] ?? 265 : 250;
export const needsReview = chord => chord.chord !== 'N' && Number.isFinite(chord.confidence) && chord.confidence < .57;
export const stamp = (value, digits = 1) => {
  const time = Number(Math.max(0, Number(value) || 0).toFixed(digits));
  return Math.floor(time / 60) + ':' + (time % 60).toFixed(digits).padStart(digits ? 3 + digits : 2, '0');
};
export const spelling = (text, pref) => pref === 'flat' ? text?.replace(/C#|D#|F#|G#|A#/g, note => ({'C#':'D♭','D#':'E♭','F#':'G♭','G#':'A♭','A#':'B♭'})[note]) : text?.replace(/#/g, '♯');

function setup(node, width, height) {
  const scale = Math.min(2, devicePixelRatio || 1);
  if (node.width !== Math.round(width * scale) || node.height !== Math.round(height * scale)) {
    node.width = Math.round(width * scale);
    node.height = Math.round(height * scale);
  }
  const ctx = node.getContext('2d');
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  ctx.clearRect(0, 0, width, height);
  return ctx;
}

function useCanvas() {
  const ref = useRef(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const element = ref.current;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}

function line(ctx, x, a, b, color) {
  ctx.strokeStyle = color;
  ctx.beginPath();
  ctx.moveTo(x + .5, a);
  ctx.lineTo(x + .5, b);
  ctx.stroke();
}

function ticks(start, span, width, paint) {
  const need = span * (83 / Math.max(1, width));
  const unit = [0.05,.1,.25,.5,1,2,5,10,15,30,60,120,300,600].find(n => n >= need) || 600;
  for (let time = Math.ceil(start / unit) * unit; time <= start + span; time += unit) {
    paint(time, unit);
  }
}

const KEYBOARD_WIDTH = 46;

function Playhead({start, span, width, subscribePosition}) {
  const bar = useRef(null);
  useLayoutEffect(() => subscribePosition(point => {
    const visible = width > KEYBOARD_WIDTH && point >= start && point <= start + span;
    bar.current.hidden = !visible;
    if (visible) {
      const x = Math.min(width - 1, KEYBOARD_WIDTH + (point - start) * (width - KEYBOARD_WIDTH) / span);
      bar.current.style.transform = `translateX(${x}px)`;
    }
  }), [start, span, width, subscribePosition]);
  return <span className="playhead" ref={bar} aria-hidden="true" hidden/>;
}

export function Timeline({start, span, currentChord, subscribePosition, wave, chords, keys, sections, beats, selected, loop, seek, onChord, onPreview,
                          onBoundary, onLoop, onHover, edit, pref, t, pan}) {
  const [ref, width] = useCanvas();
  const gesture = useRef(null);
  const chordClick = useRef(null);
  const [draft, setDraft] = useState(null);
  const h = 250;
  const chartWidth = Math.max(1, width - KEYBOARD_WIDTH);
  const convert = time => KEYBOARD_WIDTH + (time - start) * chartWidth / span;
  const chordAt = time => chords.findIndex(c => c.start <= time && time < c.end);
  const inView = item => item.start < start + span && item.end > start;

  useEffect(() => {
    if (!width) return;
    const ctx = setup(ref.current, width, h);
    ctx.fillStyle = '#111219'; ctx.fillRect(0, 0, width, h);
    ctx.fillStyle = '#151620'; ctx.fillRect(0, 26, width, 42); ctx.fillRect(0, 196, width, h - 196);
    ctx.save();
    ctx.beginPath();
    ctx.rect(KEYBOARD_WIDTH, 0, chartWidth, h);
    ctx.clip();
    ctx.font = '11px ui-monospace, monospace';
    ticks(start, span, chartWidth, (time, unit) => {
      const x = convert(time);
      line(ctx, x, 26, h, '#222330');
      ctx.fillStyle = '#9293a7';
      ctx.fillText(stamp(time, unit < 1 ? 1 : 0), x + 5, 17);
    });
    for (const event of beats) {
      if (event.time < start || event.time > start + span) continue;
      const x = convert(event.time);
      line(ctx, x, 68, 196, event.downbeat ? '#494365' : '#242538');
      if (event.downbeat) {
        ctx.fillStyle = '#af9ed0';
        ctx.fillText(String(event.bar), x + 3, 78);
      }
    }
    const trackBg = '#25263a';
    line(ctx, -1, 68, 196, trackBg);
    ctx.fillStyle = '#35314e'; ctx.fillRect(0, 131, width, 1);
    if (wave) {
      const {peaks, step} = wave;
      const first = Math.max(0, Math.floor(start / step));
      const last = Math.min(peaks.length, Math.ceil((start + span) / step));
      const max = Math.max(1, (last - first) / chartWidth);
      ctx.strokeStyle = '#a89af5'; ctx.beginPath();
      for (let i = first; i < last; i += max) {
        const index = Math.floor(i), offset = Math.min(last, Math.max(index + 1, Math.ceil(i + max)));
        let low = 0, high = 0;
        for (let j = index; j < offset; j++) {low = Math.min(low, peaks[j][0]); high = Math.max(high, peaks[j][1]);}
        const x = convert(index * step);
        ctx.moveTo(x, 131 - high * 54);
        ctx.lineTo(x, 131 - low * 54);
      }
      ctx.stroke();
    }
    let chordIndex = 0;
    for (const chord of chords) {
      const idx = chordIndex++;
      const row = draft && draft.idx === idx ? {...chord, [draft.edge]: draft.time} : chord;
      if (!inView(row)) continue;
      const x = Math.max(KEYBOARD_WIDTH, convert(row.start)), width = Math.max(1, convert(row.end) - x);
      const active = idx === currentChord;
      const hue = chordColor(chord);
      ctx.fillStyle = 'hsl(' + hue + ' 43% ' + (active ? 43 : 26) + '%)';
      ctx.fillRect(x + 1, 32, width - 1, 30);
      ctx.fillStyle = 'hsl(' + hue + ' 55% 73%)';
      ctx.fillRect(x + 1, 32, width - 1, 2);
      if (idx === selected) {
        ctx.strokeStyle = '#edebfc'; ctx.strokeRect(x + 1.5, 32.5, width - 2, 29);
      }
      if (width >= 15) {
        ctx.save(); ctx.beginPath(); ctx.rect(x + 2, 34, width - 4, 27); ctx.clip();
        ctx.font = '600 12px system-ui';
        ctx.fillStyle = '#faf7ff';
        ctx.fillText(spelling(chord.chord, pref) + (needsReview(chord) ? ' ·' : ''), x + 6, 51);
        ctx.restore();
      }
    }
    for (const item of keys) {
      if (!inView(item)) continue;
      const x = Math.max(KEYBOARD_WIDTH, convert(item.start));
      const w = Math.max(1, Math.min(width, convert(item.end)) - x);
      ctx.fillStyle = item.name ? '#253146' : '#242632'; ctx.fillRect(x + 1, 201, w - 2, 20);
      if (w > 55) {
        ctx.save(); ctx.beginPath(); ctx.rect(x, 201, w, 20); ctx.clip();
        ctx.fillStyle = '#a3bfed'; ctx.font = '11px system-ui';
        ctx.fillText(spelling(item.name, pref) || t('调性不确定','Uncertain key'), x + 7, 215); ctx.restore();
      }
    }
    for (const item of sections) {
      if (!inView(item)) continue;
      const x = Math.max(KEYBOARD_WIDTH, convert(item.start));
      const w = Math.max(1, Math.min(width, convert(item.end)) - x);
      ctx.fillStyle = '#22272c'; ctx.fillRect(x + 1, 225, w - 2, 19);
      if (w > 62) {ctx.fillStyle = '#a3bbba'; ctx.font = '10px system-ui'; ctx.fillText(item.label, x + 7, 238);}
    }
    if (loop) {
      const a = convert(loop[0]), b = convert(loop[1]);
      ctx.fillStyle = '#8271e72a'; ctx.fillRect(a, 68, b - a, 127);
      line(ctx, a, 68, 196, '#a89af5'); line(ctx, b, 68, 196, '#a89af5');
    }
    ctx.restore();
    ctx.fillStyle = '#1d1f2c';
    ctx.fillRect(0, 0, KEYBOARD_WIDTH - 1, h);
    ctx.fillStyle = '#a3a4b9';
    ctx.font = '10px system-ui';
    for (const [label, y] of [[t('时间','Time'),17],[t('和弦','Chord'),52],[wave ? t('波形','Wave') : t('节拍','Beats'),130],
      [t('调性','Key'),215],[t('段落','Part'),239]]) {
      ctx.fillText(label, 6, y);
    }
  }, [width, start, span, currentChord, wave, chords, keys, sections, beats, selected, loop, draft, pref, t]);

  function position(e) {
    const box = ref.current.getBoundingClientRect();
    const x = e.clientX - box.left, y = e.clientY - box.top;
    return {x, y, time: start + Math.max(0, Math.min(chartWidth, x - KEYBOARD_WIDTH)) / chartWidth * span};
  }
  function pointerDown(e) {
    const p = position(e);
    chordClick.current = null;
    if (e.shiftKey && p.y >= 69 && p.y < 196) {
      gesture.current = {loop: true, start: p.time};
      e.currentTarget.setPointerCapture(e.pointerId);
      return;
    }
    if (p.y >= 26 && p.y < 68) {
      if (onPreview && (p.x < KEYBOARD_WIDTH || e.button !== 0)) return;
      const idx = chordAt(p.time);
      if (idx >= 0) {
        const c = chords[idx];
        if (onPreview) {
          chordClick.current = {idx, symbol: c.chord, x: e.clientX, y: e.clientY};
        }
        const edge = Math.abs(convert(c.end) - p.x) <= 8 ? 'end' : Math.abs(convert(c.start) - p.x) <= 8 ? 'start' : null;
        if (edit && edge && c.end - c.start > .04) {
          gesture.current = {idx, edge, original: c[edge], time: c[edge]};
          e.currentTarget.setPointerCapture(e.pointerId);
        }
        if (!onPreview) onChord(idx);
        return;
      }
      if (onPreview) return;
    }
    seek(p.time);
  }
  function pointerMove(e) {
    const p = position(e);
    const click = chordClick.current;
    if (click && Math.hypot(e.clientX - click.x, e.clientY - click.y) > 5) chordClick.current = null;
    const g = gesture.current;
    if (g?.loop) return onLoop([Math.min(g.start, p.time), Math.max(g.start, p.time)]);
    if (g) {
      const c = chords[g.idx];
      const min = g.edge === 'start' ? chords[g.idx - 1]?.end ?? 0 : c.start + .015;
      const max = g.edge === 'start' ? c.end - .015 : chords[g.idx + 1]?.start ?? Infinity;
      g.time = Math.max(min, Math.min(max, p.time));
      setDraft({...g});
      return;
    }
    if (p.y >= 26 && p.y < 68) {
      const idx = chordAt(p.time);
      if (idx >= 0) {
        const c = chords[idx];
        onHover({x: e.clientX, y: e.clientY, chord: c});
        return;
      }
    }
    onHover(null);
  }
  function pointerUp() {
    const g = gesture.current;
    if (g && !g.loop && Math.abs(g.time - g.original) > .005) {
      chordClick.current = null;
      onBoundary(g.idx, g.edge, g.time);
    }
    gesture.current = null;
    setDraft(null);
  }
  return <div className="timeline-surface"><canvas ref={ref} className="timeline-canvas" height={h}
    aria-label={wave ? t('波形与和弦时间轴','Waveform and chord timeline') : t('节拍与和弦时间轴','Beat and chord timeline')}
    onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={pointerUp}
    onPointerCancel={() => {gesture.current = null; chordClick.current = null; setDraft(null);}} onPointerLeave={() => onHover(null)}
    onClick={() => {
      const click = chordClick.current;
      chordClick.current = null;
      if (click) onPreview?.(click.symbol, click.idx);
    }}
    onDoubleClick={e => {
      const p = position(e);
      if (onPreview || p.x < KEYBOARD_WIDTH || p.y < 26 || p.y >= 68) return;
      const idx = chordAt(p.time);
      if (idx >= 0) onLoop([chords[idx].start, chords[idx].end]);
    }}
    onWheel={e => {if (Math.abs(e.deltaX) > Math.abs(e.deltaY) || e.shiftKey) pan((e.deltaX || e.deltaY) / width * span);}}/>
    <Playhead {...{start, span, width, subscribePosition}}/>
  </div>;
}

export function PianoRoll({start, span, subscribePosition, notes, selection, onSelect, onUpdate, onAdd, seek, snap, t, rowSize, setRowSize}) {
  const [ref, width] = useCanvas();
  const [low, setLow] = useState(48);
  const [scratch, setScratch] = useState(null);
  const gesture = useRef(null);
  const labelWidth = KEYBOARD_WIDTH;
  const h = 258;
  const rollWidth = Math.max(1, width - labelWidth);
  const count = Math.floor(h / rowSize);
  const top = Math.min(127, low + count - 1);
  const convert = point => labelWidth + (point - start) * rollWidth / span;
  const row = pitch => (top - pitch) * rowSize;
  const flats = new Set([1, 3, 6, 8, 10]);

  useEffect(() => {
    if (!width) return;
    const ctx = setup(ref.current, width, h);
    ctx.fillStyle = '#101118'; ctx.fillRect(0, 0, width, h);
    ctx.font = '10px ui-monospace, monospace';
    for (let p = top; p >= low; p--) {
      const black = flats.has(p % 12), y = row(p);
      ctx.fillStyle = black ? '#11131c' : '#181a27'; ctx.fillRect(labelWidth, y, rollWidth, rowSize - 1);
      ctx.fillStyle = black ? '#1f2130' : '#373a4d'; ctx.fillRect(0, y, labelWidth, rowSize - 1);
      if (!black) {
        ctx.fillStyle = p % 12 === 0 ? '#e4defa' : '#9a9ab3';
        ctx.fillText(noteNames[p % 12] + (Math.floor(p / 12) - 1), 8, y + rowSize - 3);
      }
    }
    ticks(start, span, rollWidth, point => line(ctx, convert(point), 0, h, '#2a2b3e'));
    ctx.save(); ctx.beginPath(); ctx.rect(labelWidth, 0, rollWidth, h); ctx.clip();
    for (const note of notes) {
      const n = scratch?.index === note.index ? {...note, ...scratch.changes} : note;
      if (n.end <= start || n.start >= start + span || n.pitch < low || n.pitch > top) continue;
      const x = convert(n.start), y = row(n.pitch);
      const w = Math.max(2, convert(n.end) - x);
      const hue = n.track === 'bass' ? 177 : n.track === 'melody' ? 36 : 262;
      ctx.fillStyle = 'hsl(' + hue + ' 62% ' + (38 + n.velocity * .21) + '%)';
      ctx.fillRect(x, y + 1, w, rowSize - 3);
      if (selection === n.index) {ctx.strokeStyle = '#f1e9ff'; ctx.strokeRect(x + .5, y + 1.5, w - 1, rowSize - 4);}
    }
    ctx.restore();
  }, [width, low, rowSize, start, span, notes, selection, scratch]);

  function position(e) {
    const rect = ref.current.getBoundingClientRect();
    return {time: start + Math.max(0, e.clientX - rect.left - labelWidth) * span / rollWidth,
            pitch: Math.max(low, Math.min(top, top - Math.floor((e.clientY - rect.top) / rowSize)))};
  }
  return <>
    <div className="piano-surface"><canvas ref={ref} className="piano-canvas" height={h} aria-label={t('MIDI 钢琴卷帘','MIDI piano roll')}
      onPointerDown={e => {
        const p = position(e);
        const n = notes.find(n => n.pitch === p.pitch && n.start <= p.time && n.end >= p.time);
        if (!n) {seek(p.time); return;}
        onSelect(n.index);
        if (!onUpdate) {seek(n.start); return;}
        gesture.current = {note: n, at: p, resize: n.end - p.time < 8 * span / rollWidth};
        e.currentTarget.setPointerCapture(e.pointerId);
      }}
      onPointerMove={e => {
        const g = gesture.current;
        if (!g) return;
        const p = position(e);
        const duration = g.note.end - g.note.start;
        if (g.resize) g.changes = {end: Math.max(g.note.start + .015, snap(g.note.end + p.time - g.at.time))};
        else {
          const begin = Math.max(0, snap(g.note.start + p.time - g.at.time));
          g.changes = {start: begin, end: begin + duration, pitch: Math.max(0, Math.min(127, g.note.pitch + p.pitch - g.at.pitch))};
        }
        setScratch({index: g.note.index, changes: g.changes});
      }}
      onPointerUp={() => {
        const g = gesture.current;
        if (g?.changes) onUpdate(g.note.index, g.changes);
        gesture.current = null; setScratch(null);
      }}
      onPointerCancel={() => {gesture.current = null; setScratch(null);}}
      onDoubleClick={onAdd && (e => {const p = position(e); if (!notes.some(n => n.pitch === p.pitch && n.start <= p.time && n.end >= p.time)) onAdd(p.time, p.pitch);})}
    /><Playhead {...{start, span, width, subscribePosition}}/></div>
    <div className="piano-scale">
      <label>{t('音高范围','Pitch range')}<input aria-label={t('音高范围','Pitch range')} type="range" min="0" max={128 - count} value={low} onChange={e => setLow(+e.target.value)}/></label>
      <label>{t('纵向缩放','Vertical zoom')}<input aria-label={t('纵向缩放','Vertical zoom')} type="range" min="8" max="28" value={rowSize} onChange={e => setRowSize(+e.target.value)}/></label>
    </div>
  </>;
}
