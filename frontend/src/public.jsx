import React, {useEffect, useState} from 'react';
import {ArrowLeft, Clock3, ExternalLink, FileAudio, History, LoaderCircle} from 'lucide-react';
import {api} from './api';
import {spelling, stamp} from './timeline';
import {Workspace} from './workspace';

function VideoSource({track, t}) {
  return track.url && <a className="icon-button" href={track.url} target="_blank" rel="noopener noreferrer"
    aria-label={t('打开视频来源', 'Open video source')} title={t('打开视频来源', 'Open video source')}><ExternalLink size={16}/></a>;
}

export function RecentMusic({t, formatDate, enharmonic}) {
  const [feed, setFeed] = useState(null), [error, setError] = useState(false);
  const [request, setRequest] = useState({offset: 0}), [loading, setLoading] = useState(true);
  useEffect(() => {
    const {offset} = request;
    const control = new AbortController();
    api('/public/recent?offset=' + offset, 'GET', undefined, control.signal).then(result => {
      setFeed(previous => {
        const items = new Map((offset ? previous.items : []).map(track => [track.id, track]));
        for (const track of result.items) items.set(track.id, track);
        return {items: [...items.values()], more: result.has_more, next: offset + result.items.length};
      });
    }).catch(err => {if (err.name !== 'AbortError') setError(true);})
      .finally(() => {if (!control.signal.aborted) setLoading(false);});
    return () => control.abort();
  }, [request]);
  return <section className="history public-recent" aria-labelledby="recent-music">
    <div className="section-head"><h2 id="recent-music"><History size={20}/>{t('公开最近识别', 'Recently identified music')}</h2></div>
    {error && <p className="subtle" role="status">{t('暂时无法载入公开记录。', 'Public records are temporarily unavailable.')}</p>}
    {!feed && loading && <p className="subtle" role="status">{t('正在载入…', 'Loading…')}</p>}
    {feed && (!feed.items.length ? <div className="panel empty"><span><FileAudio size={21}/></span>
      <strong>{t('暂无公开识别记录。', 'No public analyses yet.')}</strong></div> :
      <ul className="panel rows">{feed.items.map(track => <li className="history-row" key={track.id}>
        <a className="file-row" href={'#public/' + track.id} aria-label={t(`查看识别结果：${track.title}`, `View results: ${track.title}`)}>
          <span className="file-icon"><FileAudio size={18}/></span><span><strong title={track.title}>{track.title}</strong>
            <small>{[stamp(track.duration), spelling(track.key?.name, enharmonic),
              Number.isFinite(track.bpm) && Math.round(track.bpm) + ' BPM'].filter(Boolean).join(' · ')}</small></span></a>
        <span className="date"><Clock3 size={13}/>{formatDate(track.completed)}</span>
        <span className="status complete"><i/>{track.detailed ? t('已完成','Complete') : t('公开摘要','Public summary')}</span>
        <VideoSource {...{track,t}}/>
      </li>)}</ul>)}
    {(error || feed?.more) && <button className="secondary more" disabled={loading} onClick={() => {
      setLoading(true); setError(false); setRequest({offset: error ? request.offset : feed.next});
    }}>{error ? t('重试', 'Retry') : loading ? t('正在载入…', 'Loading…') : t('更多公开记录', 'More public records')}</button>}
  </section>;
}

export function PublicAnalysis({id, t, enharmonic, speed, notify}) {
  const [report, setReport] = useState(null), [error, setError] = useState(null);
  useEffect(() => {
    const control = new AbortController();
    api('/public/analyses/' + id, 'GET', undefined, control.signal).then(setReport)
      .catch(err => {if (err.name !== 'AbortError') setError(err.status || 500);});
    return () => control.abort();
  }, [id]);
  if (report) return <Workspace jobId={id} publicReport={report} {...{t, enharmonic, speed, notify}}/>;
  return <main className="job-page page">
    <a className="text-button" href="#home"><ArrowLeft size={16}/>{t('返回公开记录', 'Back to public records')}</a>
    <section className="panel job-progress">
      <span className="hero-icon"><FileAudio size={25}/></span><h1>{t('公开识别结果','Public analysis')}</h1>
      {error ? <p role="alert" className="error-text">{error === 404 ? t('这条公开记录已移除或过期。','This public record was removed or has expired.') :
        t('暂时无法载入识别结果。','The analysis is temporarily unavailable.')}</p> :
        <p role="status" className="job-state"><LoaderCircle className="spinner" size={17}/>{t('正在载入…','Loading…')}</p>}
    </section>
  </main>;
}
