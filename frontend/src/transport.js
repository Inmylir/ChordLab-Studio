import {useCallback, useEffect, useRef, useState} from 'react';

export function useTransport(audio, duration, notes, speed, report, hasAudio) {
  const [time, setTime] = useState(0), [playing, setPlaying] = useState(false);
  const [sourcePreference, setSource] = useState('audio'), [rate, setRate] = useState(speed);
  const [volume, setVolume] = useState(.8), [loop, setLoop] = useState(null);
  const source = hasAudio ? sourcePreference : 'midi';
  const canPlay = duration > 0 && (source === 'audio' ? hasAudio : notes.length > 0);
  const anchor = useRef({time: 0, now: 0}), engine = useRef(null), master = useRef(null);
  const position = useRef(0), voices = useRef(new Map()), list = useRef(notes);
  const pendingSeek = useRef(null);
  const mediaClock = useRef(null), positionListeners = useRef(new Set());
  list.current = notes;
  const getPosition = useCallback(() => position.current, []);
  const subscribePosition = useCallback(listener => {
    positionListeners.current.add(listener);
    listener(position.current);
    return () => positionListeners.current.delete(listener);
  }, []);
  function publishPosition(point) {
    position.current = point;
    for (const listener of positionListeners.current) listener(point);
  }
  function applySeek() {
    const node = audio.current;
    if (!node?.readyState || pendingSeek.current === null) return;
    if (Math.abs(node.currentTime - pendingSeek.current) > .001) node.currentTime = pendingSeek.current;
    finishSeek();
  }
  function finishSeek() {
    const node = audio.current;
    if (node?.readyState && !node.seeking && pendingSeek.current!==null &&
        Math.abs(node.currentTime-pendingSeek.current)<.25) pendingSeek.current = null;
  }
  function release(voice) {
    const now = engine.current.currentTime;
    voice.gain.gain.setTargetAtTime(0, now, .015);
    voice.osc.stop(now + .07);
  }
  function silence() {
    voices.current.forEach(release);
    voices.current.clear();
  }
  function seek(value) {
    const next = Math.max(0, Math.min(duration, value));
    pendingSeek.current = next;
    // Coalesce paused scrubbing. Rapid native seeks during metadata preload
    // can stall mobile media decoders. The latest target is applied on play.
    if (playing && source==='audio') applySeek();
    mediaClock.current = null;
    publishPosition(next);
    anchor.current = {time: next, now: performance.now()};
    setTime(next);
    silence();
  }
  async function toggle() {
    if (playing) {audio.current?.pause(); setTime(position.current); setPlaying(false); return;}
    if (!canPlay) return;
    if (position.current >= duration - .02) seek(loop?.[0] || 0);
    try {
      if (source === 'audio') {
        applySeek();
        await audio.current.play();
      } else {
        const Context = window.AudioContext || window.webkitAudioContext;
        if (!engine.current) {
          engine.current = new Context();
          master.current = engine.current.createGain();
          master.current.connect(engine.current.destination);
        }
        master.current.gain.value = volume;
        await engine.current.resume();
      }
      anchor.current = {time: position.current, now: performance.now()};
      setPlaying(true);
    } catch (e) {report(source==='audio'?new Error('PLAYBACK_FAILED'):e);}
  }
  useEffect(() => {
    if (audio.current) {audio.current.playbackRate = rate; audio.current.volume = volume;}
    if (master.current) master.current.gain.value = volume;
  }, [rate, volume, duration]);
  useEffect(() => {
    mediaClock.current = null;
    anchor.current = {time: position.current, now: performance.now()};
  }, [rate, source]);
  useEffect(() => {
    if (!playing) return;
    let token;
    let updated = 0;
    function audioPosition(now) {
      const node = audio.current;
      if (pendingSeek.current !== null || !node) return pendingSeek.current ?? position.current;
      const sampled = node.currentTime;
      if (node.paused || node.seeking || node.readyState < 3) {
        mediaClock.current = null;
        return Math.max(position.current, sampled);
      }
      // Keep native audio authoritative even when its exposed clock advances in steps.
      if (mediaClock.current?.time !== sampled) mediaClock.current = {time: sampled, now};
      const estimate = sampled + Math.min(.05, (now - mediaClock.current.now) * rate / 1000);
      return Math.max(position.current, estimate);
    }
    function frame(now) {
      let point = source === 'audio' ? audioPosition(now) : anchor.current.time + (now - anchor.current.now) * rate / 1000;
      const physical = source === 'audio' ? (pendingSeek.current ?? audio.current?.currentTime ?? point) : point;
      if (loop && loop[1] - loop[0] > .06 && physical >= loop[1]) {
        seek(loop[0]); point = loop[0];
        if (source === 'audio' && audio.current.paused) audio.current.play().catch(report);
      }
      if (point >= duration && physical >= duration || source === 'audio' && audio.current?.ended) {
        audio.current?.pause(); seek(duration); setPlaying(false); return;
      }
      if (source === 'midi' && engine.current) {
        const live = new Set();
        const rows = list.current;
        let first = 0, last = rows.length;
        while (first < last) {
          const mid = (first + last) >>> 1;
          if (rows[mid].start <= point) first = mid + 1; else last = mid;
        }
        for (let i = first - 1; i >= 0 && live.size < 64; i--) {
          const n = rows[i];
          if (n.end <= point) continue;
          live.add(i);
          if (voices.current.has(i)) continue;
          const ctx = engine.current, osc = ctx.createOscillator(), gain = ctx.createGain();
          osc.type = 'triangle';
          osc.frequency.value = 440 * 2 ** ((n.pitch - 69) / 12);
          gain.gain.setValueAtTime(0, ctx.currentTime);
          gain.gain.linearRampToValueAtTime(n.velocity / 127 * .10, ctx.currentTime + .015);
          osc.connect(gain); gain.connect(master.current); osc.start();
          voices.current.set(i, {osc, gain});
        }
        for (const [i, voice] of voices.current) {
          if (!live.has(i)) {release(voice); voices.current.delete(i);}
        }
      }
      point = Math.min(point, duration);
      publishPosition(point);
      if (now - updated >= 75) {setTime(point); updated = now;}
      token = requestAnimationFrame(frame);
    }
    token = requestAnimationFrame(frame);
    return () => {cancelAnimationFrame(token); silence();};
  }, [playing, rate, source, loop, duration]);
  useEffect(() => () => {silence(); engine.current?.close();}, []);
  return {time, playing, source, canPlay, rate, volume, loop, setLoop, setRate, setVolume, seek, toggle, applySeek, finishSeek,
    getPosition, subscribePosition,
    changeSource: value => {
      audio.current?.pause(); setTime(position.current); setPlaying(false); setSource(value); silence();
      if (value === 'audio') {pendingSeek.current = position.current; applySeek();}
    }};
}
