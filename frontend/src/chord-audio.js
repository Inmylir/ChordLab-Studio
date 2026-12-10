import {useEffect, useRef, useState} from 'react';

const timbres = {
  piano: {
    attack: .009, spacing: 0, stretch: .00035,
    partials: [[1, 1, .48], [2, .48, .29], [3, .26, .19], [4, .16, .13], [6, .08, .09]],
  },
  guitar: {
    attack: .003, spacing: .024, stretch: 0,
    partials: [[1, 1, .31], [2, .62, .23], [3, .11, .14], [4, .26, .09], [5, .17, .07], [7, .08, .045]],
  },
};

function strike(context, output, pitch, at, voice, release) {
  const fundamental = 440 * 2 ** ((pitch - 69) / 12);
  for (const [harmonic, level, decay] of voice.partials) {
    const tone = context.createOscillator();
    const envelope = context.createGain();
    tone.frequency.value = fundamental * harmonic * Math.sqrt(1 + voice.stretch * (harmonic ** 2 - 1));
    envelope.gain.setValueAtTime(0, at);
    envelope.gain.linearRampToValueAtTime(level, at + voice.attack);
    envelope.gain.exponentialRampToValueAtTime(level * .2, at + voice.attack + decay);
    envelope.gain.exponentialRampToValueAtTime(.001, at + voice.attack + 2.5 * decay);
    envelope.gain.linearRampToValueAtTime(0, at + voice.attack + 2.5 * decay + .015);
    tone.connect(envelope);
    envelope.connect(output);
    tone.onended = () => {tone.disconnect(); envelope.disconnect(); release();};
    tone.start(at);
    tone.stop(at + voice.attack + 2.5 * decay + .02);
  }
}

export function useChordPreview(volume) {
  const engine = useRef(null), output = useRef(null), click = useRef(0);
  const [failed, setFailed] = useState(false);

  useEffect(() => () => {
    click.current++;
    engine.current?.close().catch(() => {});
    engine.current = null;
    output.current = null;
  }, []);

  async function play(pitches, instrument) {
    const request = ++click.current;
    try {
      const Context = window.AudioContext || window.webkitAudioContext;
      const context = engine.current ??= new Context();
      if (context.state !== 'running') await context.resume();
      if (click.current !== request) return;

      const at = context.currentTime + .01;
      output.current?.gain.setTargetAtTime(0, context.currentTime, .004);
      const mix = context.createGain();
      mix.gain.value = .16 * volume / Math.sqrt(pitches.length);
      mix.connect(context.destination);
      output.current = mix;
      const voice = timbres[instrument];
      let partials = pitches.length * voice.partials.length;
      function release() {
        if (--partials) return;
        mix.disconnect();
        if (output.current === mix) output.current = null;
      }
      pitches.forEach((pitch, index) => strike(context, mix, pitch, at + index * voice.spacing, voice, release));
      setFailed(false);
    } catch {
      if (click.current === request) setFailed(true);
    }
  }

  return {play, failed};
}
