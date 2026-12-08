import {useEffect, useRef, useState} from 'react';

export function useTransport(audio, duration, notes, speed, report) {
  const [time, setTime] = useState(0), [playing, setPlaying] = useState(false);
  const [source, setSource] = useState('audio'), [rate, setRate] = useState(speed);
  const [volume, setVolume] = useState(.8), [loop, setLoop] = useState(null);
  const anchor = useRef({time: 0, now: 0}), engine = useRef(null), master = useRef(null);
  const position = useRef(0), voices = useRef(new Map()), list = useRef(notes);
  const pendingSeek = useRef(null);
  list.current = notes;
  function applySeek() {
    const node = audio.current;
    if (node?.readyState && pendingSeek.current !== null) node.currentTime = pendingSeek.current;
  }
  function finishSeek() {
    if (pendingSeek.current === null || !audio.current) return;
    if (Math.abs(audio.current.currentTime - pendingSeek.current) < .17) pendingSeek.current = null;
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
    applySeek();
    position.current = next;
    anchor.current = {time: next, now: performance.now()};
    setTime(next);
    silence();
  }
  async function toggle() {
    if (playing) {audio.current?.pause(); setPlaying(false); return;}
    if (position.current >= duration - .02) seek(loop?.[0] || 0);
    try {
      if (source === 'audio') {
        pendingSeek.current = position.current;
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
    } catch (e) {report(e);}
  }
  useEffect(() => {
    if (audio.current) {audio.current.playbackRate = rate; audio.current.volume = volume;}
    if (master.current) master.current.gain.value = volume;
    anchor.current = {time: position.current, now: performance.now()};
  }, [rate, volume, duration]);
  useEffect(() => {
    if (!playing) return;
    let token;
    let updated = 0;
    function frame(now) {
      finishSeek();
      let point = source === 'audio' ? (pendingSeek.current ?? audio.current.currentTime) : anchor.current.time + (now - anchor.current.now) * rate / 1000;
      if (loop && loop[1] - loop[0] > .06 && point >= loop[1]) {
        seek(loop[0]); point = loop[0];
        if (source === 'audio' && audio.current.paused) audio.current.play().catch(report);
      }
      if (point >= duration || source === 'audio' && audio.current.ended) {
        audio.current.pause(); seek(duration); setPlaying(false); return;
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
      position.current = point;
      if (now - updated >= 35) {setTime(point); updated = now;}
      token = requestAnimationFrame(frame);
    }
    token = requestAnimationFrame(frame);
    return () => {cancelAnimationFrame(token); silence();};
  }, [playing, rate, source, loop, duration]);
  useEffect(() => () => {silence(); engine.current?.close();}, []);
  return {time, playing, source, rate, volume, loop, setLoop, setRate, setVolume, seek, toggle, applySeek, finishSeek,
    changeSource: value => {audio.current?.pause(); setPlaying(false); setSource(value); silence();}};
}
