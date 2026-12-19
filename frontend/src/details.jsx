import React,{useLayoutEffect,useRef,useState} from 'react';
import {Download, Headphones, Layers3, Music2, Pause, Play, Plus, Repeat2, Scissors, Trash2, Volume2} from 'lucide-react';
import {download} from './api';
import {Toolbar} from './editor';
import {stamp, spelling,chordColor} from './timeline';
import {Fingering} from './fingering';

export function ExportBar({jobId,t,notify}) {
  const [format,setFormat]=useState('zip');
  return <form className="export-bar panel" onSubmit={async e=>{
    e.preventDefault();
    const body=Object.fromEntries(new FormData(e.currentTarget));
    if (body.octave) body.octave=Number(body.octave);
    try {await download(jobId,body);} catch (error) {notify(error);}
  }}>
    <label>{t('格式','Format')}<select name="format" value={format} onChange={e=>setFormat(e.target.value)}>{['zip','mid','json','csv','lab','txt','musicxml'].map(f=><option key={f} value={f}>{f.toUpperCase()}</option>)}</select></label>
    <label>{t('结果来源','Source')}<select name="source"><option value="edited">{t('已保存的编辑','Saved edits')}</option><option value="optimized">{t('优化结果','Optimized')}</option><option value="raw">{t('原始识别','Raw analysis')}</option></select></label>
    {format==='mid'&&<label>{t('MIDI 类型','MIDI type')}<select name="midi">
      {[['transcription','原曲转录','Transcription'],['chords','和弦进行','Chord progression'],['melody','主旋律','Melody'],['bass','低音','Bass'],
        ['complete','完整分析','Full analysis'],['multitrack','多轨','Multitrack']].map(([key,zh,en])=><option key={key} value={key}>{t(zh,en)}</option>)}</select></label>}
    {['mid','zip'].includes(format)&&<>
      <label>{t('伴奏形式','Pattern')}<select name="style"><option value="block">{t('块状','Block')}</option><option value="arpeggio">{t('分解','Arpeggio')}</option><option value="piano">{t('钢琴','Piano')}</option></select></label>
      <label>{t('转位','Voicing')}<select name="voicing" defaultValue="inversion"><option value="root">{t('原位','Root')}</option><option value="inversion">{t('识别转位','Detected inversion')}</option><option value="smooth">{t('平滑声部','Voice leading')}</option></select></label>
      <label>{t('八度','Octave')}<input name="octave" type="number" min="1" max="7" defaultValue="4"/></label>
    </>}<button className="secondary"><Download size={15}/>{t('下载文件','Download')}</button>
  </form>;
}

export function NoteForm({note,t,duration,apply,remove}) {
  return <form className="note-form" onSubmit={e=>{
    e.preventDefault();
    apply(Object.fromEntries([...new FormData(e.currentTarget)].map(([k,v])=>[k,Number(v)])));
  }}>
    <label>{t('音高','Pitch')}<input name="pitch" type="number" min="0" max="127" defaultValue={note.pitch} required/></label>
    <label>{t('起点','Start')}<input name="start" type="number" min="0" max={duration} step=".000001" defaultValue={note.start} required/></label>
    <label>{t('终点','End')}<input name="end" type="number" min="0" max={duration} step=".000001" defaultValue={note.end} required/></label>
    <label>{t('力度','Velocity')}<input name="velocity" type="number" min="1" max="127" defaultValue={note.velocity} required/></label>
    {note.confidence!=null&&<span className="subtle">{t('激活分数','Activation')} {note.confidence.toFixed(2)}</span>}
    <button className="secondary small">{t('应用','Apply')}</button>
    <button type="button" className="icon-button" aria-label={t('删除音符','Delete note')} onClick={remove}><Trash2 size={16}/></button>
  </form>;
}

export function ChordPanel({chord,chords,index,view,t,enharmonic,duration,fingering,editor,select,change,insert,split,merge,remove,clear}) {
  const editable=view==='edited';
  const describe=(value)=>spelling(value,enharmonic);
  const theory={
    authentic_cadence_candidate:t('正格终止候选','Authentic cadence candidate'),secondary_dominant:t('副属和弦推测','Secondary dominant estimate'),
    modal_mixture:t('借用和弦推测','Modal mixture estimate'),chromatic:t('半音和声推测','Chromatic harmony estimate'),
  };
  return <aside className="inspector rail panel">
    <h2><Music2 size={17}/>{t('和弦详情','Chord details')}</h2>
    {chord?<><div className="current-chord" style={{'--chord-hue':chordColor(chord)}}><strong>{describe(chord.chord)}</strong><span>{stamp(chord.start,2)} – {stamp(chord.end,2)}</span></div>
      <dl><div><dt>{t('级数','Degree')}</dt><dd>{chord.roman_numeral||'—'}</dd></div>
        {chord.inferred_fields?.includes('quality') && <div><dt>{t('来源','Source')}</dt><dd>{t('七度音辅助推断','Inferred from seventh-tone evidence')}</dd></div>}
        <div><dt>{t('低音','Bass')}</dt><dd>{describe(chord.bass)||'—'}{chord.inferred_fields?.includes('bass') ? t('（推断）',' (inferred)') : ''}</dd></div>
        <div><dt>{t('分数','Score')}</dt><dd title={t('未经概率校准的识别分数','Uncalibrated recognition score')}>{chord.confidence==null?'—':chord.confidence.toFixed(2)}</dd></div>
      </dl>
      <div className="pitch-tags">{chord.notes?.map(n=><span key={n}>{describe(n)}</span>)}</div>
      <Fingering chord={chord} t={t} pref={enharmonic} fingering={fingering}/>
      {chord.theory?.length>0&&<div className="theory-items">{chord.theory.map(item=><span key={item.type}>{theory[item.type]}</span>)}</div>}
      {chord.alternatives?.length>0&&<div className="candidates"><h3>{t('候选和弦','Alternatives')}</h3>
        {chord.alternatives.map(a=><div className="alternative" key={a.chord}>
          <button className="icon-button" disabled={a.chord==='N'} aria-label={t('试听候选 ','Preview alternative ')+a.chord}
            onClick={()=>fingering.playChord(a.chord)}><Volume2 size={15}/></button>
          <button type="button" className="candidate" disabled={!editable} title={editable?t('替换为 ','Replace with ')+a.chord:undefined}
            onClick={()=>change({chord:a.chord})}><span>{describe(a.chord)}</span><span>{a.score.toFixed(2)}</span></button>
        </div>)}</div>}
      {editable&&<form className="chord-form" key={[index,chord.chord,chord.start,chord.end].join('-')} onSubmit={e=>{
        e.preventDefault();const data=new FormData(e.currentTarget);
        change({chord:String(data.get('chord')).replaceAll('♯','#').replaceAll('♭','b'),start:Number(data.get('start')),end:Number(data.get('end'))});
      }}>
        <label>{t('和弦','Chord')}<input name="chord" aria-label={t('编辑和弦','Edit chord')} defaultValue={chord.chord} maxLength="16" required/></label>
        <div className="inline-pair"><label>{t('起点 (秒)','Start (s)')}<input name="start" type="number" step=".000001" min="0" max={duration} defaultValue={chord.start} required/></label>
          <label>{t('终点 (秒)','End (s)')}<input name="end" type="number" step=".000001" min="0" max={duration} defaultValue={chord.end} required/></label></div>
        <button className="secondary small">{t('应用编辑','Apply edit')}</button>
      </form>}
    </>:<p className="subtle">{t('点击时间轴上的和弦以查看详情。','Select a chord on the timeline.')}</p>}
    {chords.length>0&&<label className="region-picker">{t('跳到和弦','Jump to chord')}<select aria-label={t('跳到和弦','Jump to chord')} value={index<0?'':index} onChange={e=>select(Number(e.target.value))}>
      <option value="" disabled>—</option>
      {chords.slice(Math.max(0,index-100),Math.max(160,index+101)).map((c,i)=><option key={i} value={Math.max(0,index-100)+i}>{stamp(c.start,2)} · {describe(c.chord)}</option>)}
    </select></label>}
    {editable&&<><div className="inspector-actions">
      <button className="icon-button" title={t('插入和弦','Insert chord')} onClick={insert}><Plus size={16}/></button>
      <button className="icon-button" title={t('拆分和弦','Split chord')} disabled={!chord} onClick={split}><Scissors size={16}/></button>
      <button className="icon-button" title={t('合并下一个和弦','Merge next chord')} disabled={!chord||!chords[index+1]} onClick={merge}><Layers3 size={16}/></button>
      <button className="icon-button" title={t('删除和弦','Delete chord')} disabled={!chord} onClick={remove}><Trash2 size={16}/></button>
      </div><Toolbar {...{editor,t,clear}}/></>}
  </aside>;
}

export function Transport({audio,path,playback:p,duration,chord,t,hasNotes,scrub,hasAudio}) {
  const scrubber = useRef(null), dragging = useRef(null);
  useLayoutEffect(() => p.subscribePosition(point => {
    if (dragging.current === null) scrubber.current.value = point;
  }), [p.subscribePosition, duration]);
  function cancelScrub(e) {
    if (dragging.current !== e.pointerId) return;
    dragging.current = null;
    e.currentTarget.value = p.getPosition();
  }
  return <div className="transport">
    {hasAudio && <audio ref={audio} src={'/api/v1'+path+'/audio'} preload="metadata" onLoadedMetadata={p.applySeek} onSeeked={p.finishSeek}/>}
    <div className="transport-play"><button className="play-button" aria-label={p.playing?t('暂停','Pause'):t('播放','Play')} onClick={p.toggle} disabled={!p.playing && !p.canPlay}>{p.playing?<Pause size={19}/>:<Play size={19}/>}</button>
      <span className="timecode">{stamp(p.time,2)} <span>/ {stamp(duration,2)}</span></span>
      <button className={'icon-button'+(p.loop?' on':'')} aria-label={t('循环播放','Loop playback')} aria-pressed={!!p.loop}
        onClick={()=>p.setLoop(p.loop?null:chord?[chord.start,chord.end]:[0,duration])}><Repeat2 size={18}/></button></div>
    <input ref={scrubber} type="range" min="0" max={duration} step=".001" defaultValue="0" aria-label={t('播放位置','Playback position')}
      onPointerDown={e=>{
        if (e.isPrimary && e.button === 0) {dragging.current=e.pointerId;e.currentTarget.setPointerCapture(e.pointerId);}
      }}
      onPointerUp={e=>{
        if (dragging.current === e.pointerId) {dragging.current=null;scrub(+e.currentTarget.value);}
      }}
      onPointerCancel={cancelScrub} onLostPointerCapture={cancelScrub}
      onChange={e=>{if(dragging.current===null)scrub(+e.currentTarget.value);}}/>
    <div className="transport-right">
      <label className="audio-source"><Headphones size={16}/><select aria-label={t('试听来源','Playback source')} value={p.source} onChange={e=>p.changeSource(e.target.value)}><option value="audio" disabled={!hasAudio}>{t('原曲','Audio')}</option><option value="midi" disabled={!hasNotes}>MIDI</option></select></label>
      <label className="volume"><Volume2 size={17}/><input type="range" min="0" max="1" step=".01" value={p.volume} aria-label={t('音量','Volume')} onChange={e=>p.setVolume(+e.target.value)}/></label>
      <select aria-label={t('播放速度','Playback speed')} value={p.rate} onChange={e=>p.setRate(+e.target.value)}>{[.5,.75,1,1.25,1.5,2].map(v=><option key={v} value={v}>{v}×</option>)}</select>
    </div>
  </div>;
}
