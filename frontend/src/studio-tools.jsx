import React, {useEffect, useRef, useState} from 'react';
import {CircleHelp, CloudUpload, Pause, Play, Search, X} from 'lucide-react';
import {stamp} from './timeline';

export function SearchBox({value,onChange,label}) {
  return <label className="song-search"><Search size={15} aria-hidden="true"/>
    <input type="search" value={value} aria-label={label} placeholder={label} maxLength={120}
      onChange={event=>onChange(event.target.value)}/>
  </label>;
}

export function useSearchTerm(input) {
  const [term,setTerm]=useState('');
  useEffect(()=>{
    const timer=setTimeout(()=>setTerm(input.trim()),input.trim()?240:0);
    return ()=>clearTimeout(timer);
  },[input]);
  return term;
}

export function Help({t}) {
  const dialog=useRef(null);
  return <>
    <button className="secondary quiet-help" onClick={()=>dialog.current.showModal()}>
      <CircleHelp size={16}/>{t('操作帮助','Quick guide')}
    </button>
    <dialog ref={dialog} className="guide panel" aria-labelledby="guide-title">
      <div className="section-head"><h2 id="guide-title">{t('工作台指南','Studio guide')}</h2>
        <button className="icon-button" onClick={()=>dialog.current.close()} aria-label={t('关闭','Close')}><X size={19}/></button></div>
      <h3>{t('选择分析模式','Choosing a mode')}</h3>
      <p>{t('快速模式适合先看和弦。需要 MIDI 时选标准模式。鼓声较强时可以试试高精度模式，处理时间会更长。','Quick gives you chords first. Choose Standard for MIDI. High detail takes longer and can help with strong percussion.')}</p>
      <h3>{t('定位与试听','Navigation and preview')}</h3>
      <p>{t('点击波形定位。打开色块试听，点和弦会按所选指法发声，播放位置保持不变。关闭后单击跳转，双击循环。','Click the waveform to seek. Chord preview plays the selected voicing without seeking. Turn it off to click to seek or double-click to loop.')}</p>
      <h3>{t('复核与保存','Review and save')}</h3>
      <p>{t('点「待复核」依次定位分数较低的和弦。分数未经概率校准。修改后分别保存和弦与 MIDI，再导出编辑结果。','Use Review to visit lower-scoring chords. Scores are uncalibrated. Save chord and MIDI edits separately before exporting.')}</p>
      <div className="guide-keys"><kbd>Space</kbd>{t('播放或暂停','Play or pause')}<kbd>[ ]</kbd>{t('前后和弦','Adjacent chords')}<kbd>← →</kbd>{t('跳转 2 秒','Seek 2 seconds')}</div>
    </dialog>
  </>;
}

// Decorative equalizer. Never used for a selected file or as a progress indicator.
export function DropMark() {
  const bars=Array.from({length:54},(_,i)=>{
    const u=i/54;
    const h=2+u*(12+31*Math.sin(9*u)**2+22*Math.sin(19*u)**2)*(.4+.6*Math.cos(i*2.34)**2);
    return <line key={i} x1={i*4} x2={i*4} y1={40-h/2} y2={40+h/2}
      strokeWidth="2.1" strokeLinecap="round" opacity={.12+.72*u}/>;
  });
  return <div className="drop-mark" aria-hidden="true">
    <svg viewBox="0 0 520 80" fill="none"><g stroke="#b49dff">{bars}</g>
      <g transform="translate(520 0) scale(-1 1)" stroke="#80d3c4">{bars}</g></svg>
    <span><CloudUpload size={29}/></span>
  </div>;
}

export function LocalPreview({file,busy,t,limit}) {
  const media=useRef(null);
  const [time,setTime]=useState(0), [duration,setDuration]=useState(0);
  const [playing,setPlaying]=useState(false), [failed,setFailed]=useState(false);
  const supported=!file.name.toLowerCase().endsWith('.ncm');
  useEffect(()=>{
    if (!supported) return;
    const node=media.current;
    const url=URL.createObjectURL(file);
    node.src=url;
    return ()=>{node.pause(); node.removeAttribute('src'); URL.revokeObjectURL(url);};
  },[file,supported]);
  useEffect(()=>{if (busy) media.current?.pause();},[busy]);
  return <div className="local-preview">
    <audio ref={media} preload="metadata" onError={()=>setFailed(true)}
      onLoadedMetadata={e=>setDuration(Number.isFinite(e.target.duration)?e.target.duration:0)}
      onTimeUpdate={e=>setTime(e.target.currentTime)} onPlay={()=>setPlaying(true)} onPause={()=>setPlaying(false)}/>
    {!supported || failed ? <small>{t('浏览器无法预听，可继续上传并由服务器解码。','Local preview unavailable. You can still upload for server decoding.')}</small> :
    <div className="local-player">
      <button className="icon-button" disabled={busy || !duration}
        aria-label={playing?t('暂停预听','Pause local preview'):t('本地预听','Preview local file')}
        onClick={()=>playing?media.current.pause():media.current.play().catch(()=>setFailed(true))}>
        {playing?<Pause size={17}/>:<Play size={17}/>}</button>
      <input type="range" min="0" max={duration||1} value={time} step=".01" disabled={busy||!duration}
        aria-label={t('预听位置','Preview position')} onChange={e=>{media.current.currentTime=+e.target.value;setTime(+e.target.value);}}/>
      <span>{stamp(Math.floor(time),0)} / {duration?stamp(Math.round(duration),0):'–:––'}</span>
    </div>}
    {duration>limit && <small className="error-text">{t('预计超过时长上限，请先裁剪音频。','This file appears to exceed the limit. Trim it first.')}</small>}
  </div>;
}

const engineChoices=['multiview','electronic','electronic-short'];

export function currentEngine(value, caps) {
  const available=caps?.chord_engines ?? engineChoices;
  return engineChoices.includes(value) && available.includes(value) ? value : 'multiview';
}

export function ModeSelect({t,caps,engine,setEngine}) {
  const available=engineChoices.filter(key=>!caps || caps.chord_engines?.includes(key));
  const labels={
    multiview:t('多窗口融合（默认）','Multi-window fusion (default)'),
    electronic:t('电子音乐 · 七和弦增强','Electronic · Seventh chords'),
    'electronic-short':t('电子音乐 · 短属七（实验）','Electronic · Short dominant 7ths (experimental)')
  };
  return <label className="engine-choice">{t('和弦识别引擎','Chord engine')}
    <select disabled={!available.length} value={currentEngine(engine,caps)} onChange={e=>setEngine(e.target.value)}>
      {available.length ? available.map(key=><option key={key} value={key}>{labels[key]}</option>) :
        <option value="multiview">{t('模型不全，使用备用识别','Limited models · fallback')}</option>}
    </select>
  </label>;
}
