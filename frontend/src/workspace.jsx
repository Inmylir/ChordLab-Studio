import React, {useEffect, useMemo, useRef, useState} from 'react';
import {ArrowLeft, ListChecks, ChevronDown, ChevronLeft, ChevronRight, Download, ExternalLink, FileAudio, Grid2X2, Keyboard,
        Layers3, LoaderCircle, Music2, Plus, RotateCcw, Target,
        Volume2, VolumeX, Waves, ZoomIn, ZoomOut} from 'lucide-react';
import {api} from './api';
import {Timeline, PianoRoll, noteNames, stamp, spelling, needsReview, chordColor} from './timeline';
import {useTransport} from './transport';
import {Toolbar, useEditor} from './editor';
import {ChordPanel, ExportBar, NoteForm, Transport} from './details';
import {useFingering} from './fingering';

const active = ['queued','running'];
const emptyWave = {peaks:[],step:1};
const empty = [];
const clamp = (n,a,b) => Math.max(a,Math.min(b,n));
const rounded = n => Number(n.toFixed(6));
const positionOf = (time, row) => row.start <= time && time < row.end;

export function Workspace({jobId,t,enharmonic,speed,labelStage,notify,navigate,separation,publicReport,describeError}) {
  const path = '/analysis/' + jobId;
  const [ownedJob,setJob]=useState(null), [wave,setWave]=useState(emptyWave), [error,setError]=useState('');
  const readOnly=Boolean(publicReport);
  const job=publicReport ?? ownedJob;
  const ready=readOnly || job?.state==='complete';
  const [chordSelection,setChord]=useState(null), [noteSelection,setNote]=useState(null);
  const [view,setView]=useState(readOnly?'optimized':'edited'), [other,setOther]=useState([]), [hover,setHover]=useState(null);
  const [zoom,setZoom]=useState(1), [viewStart,setStart]=useState(0), [follow,setFollow]=useState(true);
  const [timelineAudition,setTimelineAudition]=useState(()=>localStorage.getItem('chordlab-timeline-audition')==='on');
  const [track,setTrack]=useState('all'), [snapMode,setSnap]=useState('off'), [rowSize,setRowSize]=useState(12);
  const [stemMode,setStemMode]=useState('all');
  const [visibilityBusy,setVisibilityBusy]=useState(false);
  const [exporting,setExporting]=useState(false), [shortcuts,setShortcuts]=useState(false);
  const chordEd=useEditor(path,'chords',notify), noteEd=useEditor(path,'notes',notify);
  const audio=useRef(null);
  useEffect(() => {
    if (readOnly) return;
    let timer, abort=false;
    async function poll() {
      try {
        const result=await api(path);
        if (abort) return;
        if (result.state==='complete') {
          const [waveform,chords,notes]=await Promise.all([api(path+'/waveform'),api(path+'/chords'),api(path+'/notes')]);
          if (abort) return;
          setWave(waveform); chordEd.load(chords); noteEd.load(notes);
          if (result.warnings?.includes('MIDI_FAILED')) notify(new Error('MIDI_FAILED'));
        } else if (active.includes(result.state)) timer=setTimeout(poll,1100);
        setJob(result);
      } catch (e) {
        if (abort) return;
        if (!e.status || e.status>=500) timer=setTimeout(poll,2500);
        else {setError(e.message);notify(e);}
      }
    }
    poll();
    return () => {abort=true;clearTimeout(timer);};
  }, [path,readOnly]);

  const duration=job?.duration || 0, span=duration/zoom || 1;
  const beats=job?.rhythm?.beats ?? empty;
  const chords=readOnly ? job.chords ?? empty : view==='edited' ? chordEd.items : other;
  const noteRows=readOnly ? job.notes ?? empty : noteEd.items;
  const notes=useMemo(() => {
    const all=noteRows.map((n,index)=>({...n,index}));
    if (track==='all') return all;
    if (!['melody','bass'].includes(track)) return all.filter(n=>n.track===track);
    const bass=track==='bass';
    const candidates=all.filter(n=>!n.track.startsWith('stem-') && (bass?n.pitch<=57:n.pitch>=48)).sort((a,b)=>Math.round(a.start/.045)-Math.round(b.start/.045) ||
      (bass?a.pitch-b.pitch:(b.velocity-a.velocity)+(b.pitch-a.pitch)*.6));
    const rows=[];
    for (const n of candidates) {
      const previous=rows.at(-1);
      if (previous && (n.start<=previous.start || n.start<previous.end-.045)) continue;
      if (previous && previous.end>n.start) previous.end=n.start;
      rows.push({...n,track});
    }
    return rows;
  },[track,noteRows]);
  const synth=useMemo(()=>[...notes].sort((a,b)=>a.start-b.start),[notes]);
  const hasAudio=ready && !readOnly && !job.video_source?.expired;
  const playback=useTransport(audio,duration,synth,speed,notify,hasAudio);
  const {time,playing,loop,seek,toggle,getPosition,subscribePosition}=playback;
  const currentChord=chords.findIndex(c=>positionOf(time,c));
  const index=playing ? currentChord : chordSelection ?? currentChord;
  const chord=chords[index], note=noteRows[noteSelection];
  const flagged=useMemo(()=>chords.flatMap((c,i)=>needsReview(c)?[i]:[]),[chords]);
  const neighborhood=Math.max(0,Math.min(index-2,chords.length-5));
  const fingering=useFingering(chord?.chord,playback.volume);
  useEffect(() => {localStorage.setItem('chordlab-timeline-audition',timelineAudition?'on':'off');},[timelineAudition]);
  function pan(value) {setStart(clamp(value,0,Math.max(0,duration-span)));}
  function magnify(factor) {
    const next=clamp(zoom*factor,1,Math.max(1,Math.min(512,duration/1.5))), width=duration/next;
    setZoom(next);setStart(clamp(getPosition()-width*.35,0,Math.max(0,duration-width)));
  }
  useEffect(() => {
    if (follow && playing && (time<viewStart || time>=viewStart+span*.97)) pan(time-span*.06);
  },[time,playing,follow,viewStart,span]);
  useEffect(() => {if (playing) setChord(null);}, [playing]);
  useEffect(() => {
    if (!ready) return;
    function keyboard(e) {
      if (e.target.closest('input,select,textarea,button,[contenteditable]') || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.code==='BracketLeft') {e.preventDefault();selectChord(index-1);}
      if (e.code==='BracketRight') {e.preventDefault();selectChord(index+1);}
      if (e.code==='Space') {e.preventDefault();toggle();}
      if (e.code==='ArrowLeft') {e.preventDefault();seek(getPosition()-(e.shiftKey?10:2));}
      if (e.code==='ArrowRight') {e.preventDefault();seek(getPosition()+(e.shiftKey?10:2));}
    }
    window.addEventListener('keydown',keyboard);
    return ()=>window.removeEventListener('keydown',keyboard);
  },[ready,playing,playback.source,playback.rate,playback.canPlay,loop,duration,index,chords,viewStart,span]);

  async function jobAction(action, body) {
    try {
      const result=await api(path+'/'+action,'POST',body);
      if (result.id===jobId) setJob(j=>({...j,...result})); else navigate('project/'+result.id);
    } catch (e) {notify(e);}
  }
  async function setPublished(published) {
    setVisibilityBusy(true);
    try {
      await api(path+'/visibility','PATCH',{published});
      setJob(old => ({...old,published,public_report:published}));
    } catch (e) {notify(e);}
    finally {setVisibilityBusy(false);}
  }
  async function viewChange(next) {
    try {
      if (next!=='edited') setOther((await api(path+'/chords?source='+next)).items);
      setView(next);setChord(null);
    } catch (e) {notify(e);}
  }
  function previewChord(symbol, idx) {
    if (!playing) setChord(idx);
    fingering.playChord(symbol);
  }
  function selectChord(idx) {
    if (!chords[idx]) return;
    const point=chords[idx].start;
    if (loop && (point<loop[0] || point>=loop[1])) playback.setLoop(null);
    if (point<viewStart || point>=viewStart+span*.97) pan(point-span*.18);
    setChord(playing ? null : idx);
    seek(point);
  }
  function changeChords(rows) {chordEd.change([...rows].sort((a,b)=>a.start-b.start));}
  function changeChord(idx,fields) {changeChords(chords.map((c,i)=>i===idx?{...c,...fields}:c));}
  function split(idx=index, replacement=false) {
    const c=chords[idx];
    if (!c || c.end-c.start<.034) return;
    const point=rounded(time>c.start+.016 && time<c.end-.016?time:(c.start+c.end)*.5);
    changeChords([...chords.slice(0,idx),{...c,end:point},{...c,start:point,...(replacement?blankChord():{})},...chords.slice(idx+1)]);
    setChord(idx+1);
  }
  function blankChord() {return {chord:'N',notes:[],alternatives:[],root:null,bass:null,roman_numeral:null,confidence:null};}
  function insert() {
    const idx=chords.findIndex(c=>positionOf(time,c));
    if (idx>=0) {split(idx,true);return;}
    const end=Math.min(chords.find(c=>c.start>time)?.start || duration,time+1);
    if (end-time<.015) return;
    changeChords([...chords,{...blankChord(),start:rounded(time),end:rounded(end)}]);
    setChord(null);
  }
  function merge() {
    if (!chord || !chords[index+1]) return;
    changeChords(chords.flatMap((c,i)=>i===index?[{...c,end:chords[index+1].end}]:i===index+1?[]:[c]));
  }
  function nearest(value) {
    return beats.reduce((best,b)=>Math.abs(value-b.time)<Math.abs(value-best)?b.time:best,0);
  }
  function snap(value) {return snapMode==='beats'?nearest(value):snapMode==='tenth'?Math.round(value*10)/10:value;}
  function changeNote(idx,fields) {
    noteEd.change(noteEd.items.map((old,i)=>{
      if (i!==idx) return old;
      const n={...old,...fields};
      n.start=rounded(clamp(n.start,0,duration-.015));
      n.end=rounded(clamp(n.end,n.start+.015,duration));
      return n;
    }));
  }
  function addNote(point=time,pitch=60) {
    const start=rounded(clamp(snap(point),0,duration-.03));
    setNote(noteEd.items.length);
    noteEd.change([...noteEd.items,{start,end:rounded(Math.min(start+.3,duration)),pitch,velocity:84,
      track:track==='all'?'transcription':track}]);
  }
  function quantize() {
    if (!beats.length) return;
    noteEd.change(noteEd.items.map(n=>{
      const start=clamp(nearest(n.start),0,duration-.03);
      return {...n,start:rounded(start),end:rounded(Math.min(duration,start+n.end-n.start))};
    }));
  }

  if (error || !ready) return <main className="job-page page">
    <a href="#home" className="text-button"><ArrowLeft size={17}/>{t('返回工作台','Back to studio')}</a>
    <section className="panel job-progress"><span className="hero-icon"><FileAudio size={25}/></span>
      <h1>{job?.filename||t('打开分析','Opening analysis')}</h1>
      <p className="job-state" role="status">{!error&&(!job||active.includes(job.state))&&<LoaderCircle className="spinner" size={17}/>}
        {error?t('无法打开该分析','Could not open this analysis'):job?labelStage(job.stage):t('正在载入…','Loading…')}</p>
      {job?.error&&<p className="error-text">{describeError?.(job.error) ?? job.error}</p>}
      {active.includes(job?.state)?<button className="secondary" disabled={job.cancel} onClick={()=>jobAction('cancel')}>{t('取消任务','Cancel job')}</button>:
        ['failed','cancelled'].includes(job?.state)&&<button className="primary" onClick={()=>jobAction('retry')}><RotateCcw size={16}/>{t('重新分析','Analyze again')}</button>}
    </section>
  </main>;

  const stemLabels={drums:t('鼓组','Drums'),bass:t('低音','Bass'),other:t('其他伴奏','Other accompaniment'),vocals:t('人声','Vocals')};
  const tracks=['all',...new Set(noteRows.map(n=>n.track).filter(n=>!['melody','bass'].includes(n))),'melody','bass'];
  const back=readOnly ? t('返回公开记录','Back to public records') : t('返回工作台','Back to studio');
  return <main className="workbench">
    <div className="project-head"><div className="project-title">
      <a className="icon-button" href="#home" aria-label={back}><ArrowLeft size={19}/></a>
      <div><h1>{readOnly ? job.title : job.filename}</h1><span>{stamp(duration)} · {readOnly ? t('公开识别 · 只读','Public analysis · Read-only') : t('音频分析','Audio analysis')}</span></div>
      </div><div className="inline-wrap"><button className="secondary" onClick={()=>setShortcuts(!shortcuts)}><Keyboard size={16}/>{t('快捷键','Shortcuts')}</button>
      {readOnly ? job.url && <a className="icon-button" href={job.url} target="_blank" rel="noopener noreferrer" aria-label={t('打开视频来源','Open video source')}><ExternalLink size={17}/></a> :
        <button className="primary" onClick={()=>setExporting(!exporting)}><Download size={16}/>{t('导出','Export')}<ChevronDown size={14}/></button>}</div></div>
    {shortcuts&&<div className="help-strip"><kbd>Space</kbd>{t('播放 / 暂停','Play / pause')} · <kbd>← →</kbd>{t('跳转 2 秒','Seek 2 sec')} · <kbd>[ ]</kbd>{t('前后和弦','Adjacent chords')} · <kbd>Shift</kbd>{t('拖选时间轴区间循环','Drag on the timeline to loop')}</div>}
    {exporting&&<ExportBar {...{jobId,t,notify}}/>}
    {job.video_source?.expired && <p className="help-strip">{t('原音频暂存已清理，仍可查看和导出分析。','The temporary source audio expired. Analysis and exports are available.')}</p>}
    {readOnly && !job.detailed && <p className="help-strip">{t('此记录公开了时长、调性和节拍摘要。','This record shares a summary of duration, key and tempo.')}</p>}
    <div className="desk">
      <aside className="rail panel"><h2><FileAudio size={16}/>{t('项目信息','Project info')}</h2>
        <dl>{[[t('调性','Key'),spelling(job.key?.name,enharmonic)],['Camelot',job.key?.camelot],
          [t('关系调','Relative key'),spelling(job.key?.relative,enharmonic)],['BPM',(job.rhythm?.bpm ?? job.bpm)?.toFixed(1)],
          [t('拍号','Meter'),(job.rhythm?.meter ?? job.meter)||t('不确定','Uncertain')]].map(([key,val])=><div key={key}><dt>{key}</dt><dd>{val||'—'}</dd></div>)}</dl>
        <div className="rail-divider"/><h2><Layers3 size={16}/>{t('分析轨道','Analysis tracks')}</h2>
        <ul className="track-list"><li><Waves size={14}/>{readOnly?t('节拍','Beats'):t('原曲波形','Audio waveform')}</li><li><Grid2X2 size={14}/>{t('和弦 / 调性','Chords / key')}</li>
          <li><Music2 size={14}/>MIDI · {noteRows.length}</li></ul>
        {!readOnly && <><p className="rail-hint">{job.models?.chord}</p>
        <div className="public-owner-actions">
          {job.published && <a className="text-button" href={'#public/'+job.id}>{t('查看公开结果','View public results')}</a>}
          {job.published && <button className="secondary small" disabled={visibilityBusy} onClick={()=>setPublished(false)}>{t('从最近识别移除','Remove from public list')}</button>}
          {!job.public_report && <button className="secondary small" disabled={visibilityBusy} onClick={()=>setPublished(true)}>{t('公开识别结果','Publish analysis results')}</button>}
        </div>
        {job.midi_state!=='completed'&&!job.video_source?.expired&&<button className="secondary" onClick={()=>jobAction('transcribe')}>{t('运行 MIDI 转录','Transcribe MIDI')}</button>}
        {separation?.available && !job.video_source?.expired && duration<=separation.max_seconds && <div className="stem-controls">
          <label>{t('分轨转录对象','Stem transcription')}<select value={stemMode} onChange={event=>setStemMode(event.target.value)}>
            <option value="all">{t('所有可转录声部','All pitched stems')}</option>
            <option value="accompaniment">{t('伴奏','Accompaniment')}</option>
            <option value="vocals">{stemLabels.vocals}</option>
            <option value="bass">{stemLabels.bass}</option>
          </select></label>
          <button className="secondary" onClick={()=>jobAction('separate',{source:stemMode})}>{t('分析分轨','Analyze stems')}</button>
        </div>}
        {!!job.stems?.length && !job.video_source?.expired && <div className="stem-controls">
          <h2>{t('下载分离音频','Download stems')}</h2>
          <ul className="track-list">{job.stems.map(stem=><li key={stem}><Download size={14}/>
            <a href={'/api/v1'+path+'/stems/'+stem}>{stemLabels[stem]}</a></li>)}</ul>
        </div>}</>}
      </aside>
      <section className="center-desk">
        <section className="panel timeline-panel"><div className="strip"><h2><Waves size={16}/>{t('音频时间轴','Audio timeline')}</h2>
          <div className="inline-wrap timeline-tools"><button type="button" className={'icon-button timeline-audition'+(timelineAudition?' on':'')}
            title={timelineAudition?t('只试听，不改变播放位置','Preview without seeking'):t('单击跳转，双击循环','Click to seek, double-click to loop')}
            aria-pressed={timelineAudition} onClick={()=>setTimelineAudition(value=>!value)}>
            {timelineAudition?<Volume2 size={16} aria-hidden="true"/>:<VolumeX size={16} aria-hidden="true"/>}{t('色块试听','Chord preview')}
          </button>{!readOnly && <select value={view} aria-label={t('和弦来源','Chord source')} onChange={e=>viewChange(e.target.value)}>
            <option value="edited">{t('编辑视图','Editable')}</option><option value="optimized">{t('优化结果','Optimized')}</option><option value="raw">{t('原始识别','Raw analysis')}</option></select>}
            <button className="icon-button" aria-label={t('缩小时间轴','Zoom out timeline')} onClick={()=>magnify(1/1.7)}><ZoomOut size={17}/></button>
            <button className="icon-button" aria-label={t('放大时间轴','Zoom in timeline')} onClick={()=>magnify(1.7)}><ZoomIn size={17}/></button>
            <button className={'icon-button'+(follow?' on':'')} aria-label={t('跟随播放','Follow playhead')} aria-pressed={follow} onClick={()=>setFollow(!follow)}><Target size={17}/></button></div></div>
          {chords.length>0 && <div className="chord-nav" role="group" aria-label={t('和弦导航','Chord navigation')}>
            <button className="icon-button" disabled={index<=0} aria-label={t('上一个和弦','Previous chord')} title={t('上一个和弦 [','Previous chord [')} onClick={()=>selectChord(index-1)}><ChevronLeft size={18}/></button>
            <div className="neighbors">{chords.slice(neighborhood,neighborhood+5).map((c,i)=>{
              const n=neighborhood+i;
              return <button key={n} className="neighbor" aria-current={index===n?'true':undefined}
                style={{'--hue':chordColor(c)}} title={stamp(c.start)+' · '+spelling(c.chord,enharmonic)}
                aria-label={t('定位到 ','Seek to ')+stamp(c.start)+' '+spelling(c.chord,enharmonic)}
                onClick={()=>selectChord(n)}>{spelling(c.chord,enharmonic)}</button>;
            })}</div>
            <button className="icon-button" disabled={index>=chords.length-1} aria-label={t('下一个和弦','Next chord')} title={t('下一个和弦 ]','Next chord ]')} onClick={()=>selectChord(index+1)}><ChevronRight size={18}/></button>
            <button className="review" disabled={!flagged.length} title={t('定位下一个分数低于 0.57 的和弦，曲尾返回开头','Next score below 0.57, wrapping to the first match')}
              onClick={()=>selectChord(flagged.find(i=>i>index)??flagged[0])}><ListChecks size={16}/>{t('待复核','Review')} {flagged.length}</button>
          </div>}
          <Timeline start={viewStart} span={span} {...{currentChord,subscribePosition,chords,beats,loop,t}} wave={readOnly?null:wave}
            keys={job.keys ?? empty} sections={job.structure ?? empty}
            selected={index} seek={p=>{seek(p);setChord(null);}} onChord={selectChord} onPreview={timelineAudition?previewChord:undefined}
            onBoundary={(idx,edge,value)=>changeChord(idx,{[edge]:rounded(clamp(value,0,duration))})} onLoop={playback.setLoop}
            onHover={setHover} edit={!readOnly && view==='edited'} pref={enharmonic} pan={delta=>pan(viewStart+delta)}/>
          <div className="scrollbar">
            <button className="icon-button" aria-label={t('向左滚动','Scroll left')} onClick={()=>pan(viewStart-span*.4)}><ChevronLeft size={16}/></button>
            <input type="range" min="0" max={Math.max(.001,duration-span)} step=".001" value={viewStart} disabled={zoom===1} aria-label={t('时间轴滚动','Scroll timeline')} onChange={e=>pan(+e.target.value)}/>
            <button className="icon-button" aria-label={t('向右滚动','Scroll right')} onClick={()=>pan(viewStart+span*.4)}><ChevronRight size={16}/></button>
          </div>
        </section>
        <section className="panel piano-panel"><div className="strip"><h2><Keyboard size={17}/>{t('钢琴卷帘','Piano roll')}</h2>
          <div className="inline-wrap"><select aria-label={t('当前声部','Current voice')} value={track} onChange={e=>{setTrack(e.target.value);setNote(null);}}>
            {tracks.map(x=><option key={x} value={x}>{x==='all'?t('所有音符','All notes'):x==='melody'?t('旋律估计','Melody estimate'):x==='bass'?t('低音估计','Bass estimate'):(x.startsWith('stem-')?stemLabels[x.slice(5)]||x:x)}</option>)}</select>
            {!readOnly && <><select aria-label={t('吸附','Snap')} value={snapMode} onChange={e=>setSnap(e.target.value)}>
              <option value="off">{t('自由编辑','Free edit')}</option><option value="tenth">0.1 s</option><option value="beats" disabled={!beats.length}>{t('吸附节拍','Snap to beat')}</option></select>
            <button className="icon-button" aria-label={t('新增音符','Add note')} onClick={()=>addNote()}><Plus size={17}/></button></>}</div></div>
          <PianoRoll start={viewStart} {...{span,subscribePosition,notes,seek,snap,t,rowSize,setRowSize}} selection={noteSelection}
            onSelect={setNote} onUpdate={readOnly?undefined:changeNote} onAdd={readOnly?undefined:addNote}/>
          {readOnly ? note && <p className="strip subtle">
            <strong>{noteNames[note.pitch%12]}{Math.floor(note.pitch/12)-1}</strong>
            <span>{stamp(note.start,2)} – {stamp(note.end,2)}</span><span>{t('力度','Velocity')} {note.velocity}</span>
          </p> : <>
            <div className="strip piano-foot"><button className="secondary small" disabled={!beats.length||!noteRows.length} onClick={quantize}>
              {t('按节拍量化','Quantize to beats')}</button><Toolbar editor={noteEd} clear={()=>setNote(null)} t={t}/></div>
            {note&&<NoteForm key={[noteSelection,note.start,note.end,note.pitch,note.velocity].join('-')} {...{note,t,duration}}
              apply={fields=>changeNote(noteSelection,fields)} remove={()=>{noteEd.change(noteRows.filter((_,i)=>i!==noteSelection));setNote(null);}}/>}
          </>}
        </section>
      </section>
      <ChordPanel key={view} {...{chord,chords,index,view,t,enharmonic,duration,fingering,merge,insert}} editor={chordEd} change={fields=>changeChord(index,fields)}
        select={selectChord} split={()=>split()} clear={()=>setChord(null)}
        remove={()=>{changeChords(chords.filter((_,i)=>i!==index));setChord(null);}}/>
    </div>
    {hover&&<div className="chord-tooltip" style={{left:Math.min(window.innerWidth-205,hover.x+12),top:Math.min(window.innerHeight-75,hover.y+14)}}>
      <strong>{spelling(hover.chord.chord,enharmonic)}</strong> · {stamp(hover.chord.start,2)}–{stamp(hover.chord.end,2)}
      <small>{hover.chord.notes?.map(n=>spelling(n,enharmonic)).join(' · ')} {hover.chord.confidence==null?'':' / '+hover.chord.confidence.toFixed(2)}</small></div>}
    <Transport {...{audio,path,playback,duration,chord,t,hasAudio}} hasNotes={notes.length>0}
      scrub={value=>{seek(value);if(follow)pan(value-span*.25);setChord(null);}}/>
  </main>;
}
