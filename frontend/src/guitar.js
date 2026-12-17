// Standard tuning. Array index 0 is the low E (sixth string).
export const tuning = [40, 45, 50, 55, 59, 64];

// Relative frets of common movable E and A forms. The pitch and bass tests
// below still apply to every form, including inversions and slash chords.
const movable = new Set([
  '022100', '022000', '020100', '020000', '022200',
  'x02220', 'x02210', 'x02020', 'x02010', 'x02120', 'x02200', 'x02230',
]);

// Favor familiar open fingerings over equally valid but more awkward reaches.
const openForms = new Map(Object.entries({
  x32010:'032010', x32000:'032000', x32310:'032410', xx0232:'000132', xx0231:'000231',
  xx0212:'000213', '022100':'023100', '022000':'023000', '020100':'020100',
  '320003':'320004', '320033':'320034', '320001':'320001', x02220:'001230',
  x02210:'002310', x02020:'001020', x02010:'002010', x02120:'002130',
}));

export function assignFingers(frets) {
  const stops = frets.map((fret, string) => ({fret, string})).filter(s => s.fret > 0)
    .sort((a,b) => a.fret - b.fret || a.string - b.string);
  const position = stops[0]?.fret ?? 0;
  if (stops.length && stops.at(-1).fret - position > 3) return null;
  const open = openForms.get(frets.map(f => f < 0 ? 'x' : f).join(''));
  if (open) return {position, fingers:[...open].map(Number), barre:null, used:stops.length, familiar:true};
  const first = frets.indexOf(position), last = frets.lastIndexOf(position);
  // A higher fret can sound above the index finger. Open or muted strings
  // inside its span would be stopped by the barre and invalidate the diagram.
  const barre = position && last > first && frets.slice(first, last + 1).every(fret => fret >= position)
    ? {fret:position, first, last} : null;
  const singles = barre ? stops.filter(s => s.fret !== position) : stops;
  const used = singles.length + Number(!!barre);
  if (used > 4) return null;
  const fingers = Array(6).fill(0);
  if (barre) for (const {fret, string} of stops) if (fret === position) fingers[string] = 1;
  let next = barre ? 2 : 1;
  singles.forEach(({fret, string}, i) => {
    const preferred = fret - position + 1;
    const highest = 5 - (singles.length - i);
    fingers[string] = Math.min(highest, Math.max(preferred, next));
    next = fingers[string] + 1;
  });
  return {position, fingers, barre, used};
}

export function guitarShapes(tones, bass) {
  if (!tones.length) return [];
  const needed = tones.reduce((mask, pitch) => mask | 1 << pitch, 0);
  const allowed = needed | 1 << bass;
  const candidates = [];
  const shape = [];
  for (let first = 1; first <= 12; first++) {
    const options = tuning.map(open => [-1, 0, first, first + 1, first + 2, first + 3]
      .filter(fret => fret === -1 || (allowed & (1 << ((open + fret) % 12)))));
    function choose(string, mask, lowest, count, cost, skipped) {
      if (string === tuning.length) {
        if ((mask & needed) !== needed || lowest % 12 !== bass) return;
        const hand = assignFingers(shape);
        if (!hand || (hand.position || 1) !== first) return;
        const relative = shape.map(f => f < 0 ? 'x' : f - first).join('');
        const familiar = hand.barre && movable.has(relative);
        const mini = relative === 'xx2100';
        const score = cost + (6 - count) * 2 + hand.used * .2 + (hand.barre ? .45 : 0)
          - (hand.familiar ? 5 : familiar ? 3.5 : mini ? 2.5 : 0);
        candidates.push({...hand, frets:[...shape], open:shape.includes(0), score});
        return;
      }
      for (const fret of options[string]) {
        shape[string] = fret;
        if (fret === -1) choose(string + 1, mask, lowest, count, cost, skipped + (count > 0));
        else {
          const midi = tuning[string] + fret;
          choose(string + 1, mask | (1 << (midi % 12)), Math.min(lowest, midi),
                 count + 1, cost + fret * .29 + skipped * 3, 0);
        }
      }
    }
    choose(0, 0, Infinity, 0, 0, 0);
  }
  const ranked = candidates.sort((a,b) => a.score - b.score);
  const positions = new Map();
  for (const option of ranked) {
    const {barre, position, open} = option;
    const group = [position, open, barre ? barre.last - barre.first : 0].join('/');
    if (!positions.has(group)) positions.set(group, option);
  }
  // Keep an accessible movable alternative even when open shapes rank highly.
  const movableChoice = ranked.find(s => s.barre && s.barre.last - s.barre.first >= 4 && !s.open);
  const picks = [...new Set([...positions.values(), ...ranked])].slice(0, 6);
  if (movableChoice && !picks.includes(movableChoice)) picks[picks.length - 1] = movableChoice;
  return picks;
}
