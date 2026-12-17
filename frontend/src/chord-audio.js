import {useEffect, useRef, useState} from 'react';
import piano from './voicing/piano.mp3';
import guitar from './voicing/guitar.mp3';

// Each stereo recording occupies three seconds. Adjacent keys use the closest
// recording so pitch shifting stays within a semitone across all fingerings.
const voices = {
  piano: {url: piano, first: 48, spacing: 0, sustain: 1.75},
  guitar: {url: guitar, first: 40, spacing: .024, sustain: 1.30},
};

async function decode(context, voice) {
  const response = await fetch(voice.url);
  if (!response.ok) throw new Error('Sample unavailable');
  return context.decodeAudioData(await response.arrayBuffer());
}

function strike(context, mix, buffer, voice, pitch, at, release) {
  const index = Math.max(0, Math.min(Math.round(buffer.duration / 3) - 1, Math.round((pitch - voice.first) / 3)));
  const semitones = pitch - (voice.first + index * 3);
  const source = context.createBufferSource();
  source.buffer = buffer;
  source.playbackRate.value = 2 ** (semitones / 12);
  const envelope = context.createGain();
  const end = at + 2.88 / source.playbackRate.value;
  envelope.gain.setValueAtTime(1, at + voice.sustain);
  envelope.gain.exponentialRampToValueAtTime(.001, end);
  source.connect(envelope);
  envelope.connect(mix);
  source.onended = () => {
    source.disconnect();
    envelope.disconnect();
    release();
  };
  source.start(at, index * 3, 2.89);
  source.stop(end);
}

export function useChordPreview(volume) {
  const engine = useRef(null), output = useRef(null), click = useRef(0);
  const samples = useRef(new Map());
  const [failed, setFailed] = useState(false);

  useEffect(() => () => {
    click.current++;
    samples.current.clear();
    engine.current?.close().catch(() => {});
    engine.current = null;
    output.current = null;
  }, []);

  async function play(pitches, instrument) {
    const request = ++click.current;
    try {
      const Context = window.AudioContext || window.webkitAudioContext;
      const context = engine.current ??= new Context();
      const voice = voices[instrument];
      if (context.state !== 'running') await context.resume();
      if (click.current !== request) return;
      output.current?.gain.setTargetAtTime(0, context.currentTime, .012);
      if (!samples.current.has(instrument)) {
        const pending = decode(context, voice).catch(error => {
          if (samples.current.get(instrument) === pending) samples.current.delete(instrument);
          throw error;
        });
        samples.current.set(instrument, pending);
      }
      const buffer = await samples.current.get(instrument);
      if (click.current !== request) return;
      const at = context.currentTime + .012;
      const mix = context.createGain();
      mix.gain.value = .49 * volume / Math.sqrt(pitches.length);
      mix.connect(context.destination);
      output.current = mix;
      let remaining = pitches.length;
      function release() {
        if (--remaining) return;
        mix.disconnect();
        if (output.current === mix) output.current = null;
      }
      pitches.forEach((pitch, index) => strike(context, mix, buffer, voice, pitch, at + index * voice.spacing, release));
      setFailed(false);
    } catch {
      if (click.current === request) setFailed(true);
    }
  }

  return {play, failed};
}
