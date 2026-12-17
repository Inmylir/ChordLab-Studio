import assert from 'node:assert/strict';
import {test} from 'node:test';
import {assignFingers, guitarShapes, tuning} from '../src/guitar.js';

test('full, five-string and mini index barres use conventional shapes', () => {
  const [f, mini] = guitarShapes([5,9,0],5);
  assert.deepEqual(f.frets,[1,3,3,2,1,1]);
  assert.deepEqual(f.fingers,[1,3,4,2,1,1]);
  assert.deepEqual(f.barre,{fret:1, first:0, last:5});
  assert.deepEqual(mini.frets,[-1,-1,3,2,1,1]);
  assert.deepEqual(mini.barre,{fret:1, first:4, last:5});
  const [bm] = guitarShapes([11,2,6],11);
  assert.deepEqual(bm.frets,[-1,2,4,4,3,2]);
  assert.deepEqual(bm.fingers,[0,1,3,4,2,1]);
  assert.deepEqual(bm.barre,{fret:2, first:1, last:5});
  const [fm] = guitarShapes([5,8,0],5);
  assert.deepEqual(fm.fingers,[1,3,4,1,1,1]);
});

test('open and muted strings interrupt a barre', () => {
  for (const gap of [-1,0]) {
    assert.equal(assignFingers([1,3,gap,2,1,1]),null);
    assert.equal(assignFingers([1,-1,gap,2,1,1]).barre,null);
  }
  assert.deepEqual(guitarShapes([2,6,9],2)[0].frets,[-1,-1,0,2,3,2]);
});

test('root, bass, chord tones and left hand stay consistent across the vocabulary', () => {
  const qualities = [[0,4,7],[0,3,7],[0,4,7,10],[0,4,7,11],[0,3,7,10],[0,3,6],
    [0,4,8],[0,2,7],[0,5,7],[0,4,7,9],[0,3,7,9],[0,3,6,10],[0,3,6,9],
    [0,4,7,10,2],[0,4,7,11,2],[0,3,7,10,2],[0,4,7,2],[0,3,7,11]];
  let shapes=0, barres=0, unavailable=0;
  for (let root=0;root<12;root++) for (const intervals of qualities) {
    const tones=intervals.map(i=>(root+i)%12);
    for (const bass of tones) {
      const choices=guitarShapes(tones,bass);
      if (!choices.length) unavailable++;
      for (const {frets,barre,fingers,used} of choices) {
        shapes++;
        const pitches=frets.flatMap((f,i)=>f<0?[]:[tuning[i]+f]);
        assert.equal(Math.min(...pitches)%12,bass);
        assert.deepEqual(new Set(pitches.map(n=>n%12)),new Set(tones));
        assert.equal(new Set(fingers.filter(Boolean)).size,used);
        assert.ok(used<=4);
        for (let i=0;i<6;i++) {
          assert.equal(fingers[i]>0,frets[i]>0);
          assert.ok(fingers[i]<=4);
        }
        if (!barre) continue;
        barres++;
        assert.equal(fingers[barre.first],1);
        assert.equal(fingers[barre.last],1);
        for (let i=barre.first;i<=barre.last;i++) {
          assert.ok(frets[i]>=barre.fret);
          assert.equal(frets[i]===barre.fret,fingers[i]===1);
        }
      }
    }
  }
  console.log({shapes,barres,unavailable});
  assert.ok(shapes>1000 && barres>100);
});
