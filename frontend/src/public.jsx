import React, {useEffect, useState} from 'react';
import {ArrowLeft, ChevronRight, Clock3, ExternalLink} from 'lucide-react';
import {api} from './api';
import {noteNames, spelling, stamp} from './timeline';

const date = (value, lang) => new Intl.DateTimeFormat(lang ? 'en' : 'zh-CN', {
  dateStyle: 'medium', timeStyle: 'short',
}).format(value * 1000);

function VideoSource({track, t}) {
  return track.url && <a className="icon-button" href={track.url} target="_blank" rel="noopener noreferrer"
    aria-label={t('打开视频来源', 'Open video source')} title={t('打开视频来源', 'Open video source')}><ExternalLink size={16}/></a>;
}

export function RecentMusic({t, lang, enharmonic}) {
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
  return <section className="public-recent panel" aria-labelledby="recent-music">
    <h2 id="recent-music"><Clock3 size={18}/>{t('公开最近识别', 'Recently identified music')}</h2>
    {error && <p className="subtle" role="status">{t('暂时无法载入公开记录。', 'Public records are temporarily unavailable.')}</p>}
    {!feed && loading && <p className="subtle" role="status">{t('正在载入…', 'Loading…')}</p>}
    {feed && (!feed.items.length ? <p className="subtle">{t('暂无公开识别记录。', 'No public analyses yet.')}</p> :
      <ul>{feed.items.map(track => <li key={track.id}>
        <div><strong>{track.title}</strong>
          <small>{[spelling(track.key?.name, enharmonic), Number.isFinite(track.bpm) && Math.round(track.bpm) + ' BPM',
            date(track.completed, lang)].filter(Boolean).join(' · ')}</small></div>
        <span className="public-track-actions">
          <a className="text-button" href={'#public/' + track.id} aria-label={t(`查看识别结果：${track.title}`, `View results: ${track.title}`)}>
            {t('查看结果', 'View results')}<ChevronRight size={16}/>
          </a><VideoSource {...{track,t}}/>
        </span>
      </li>)}</ul>)}
    {(error || feed?.more) && <button className="secondary" disabled={loading} onClick={() => {
      setLoading(true); setError(false); setRequest({offset: error ? request.offset : feed.next});
    }}>{error ? t('重试', 'Retry') : loading ? t('正在载入…', 'Loading…') : t('更多公开记录', 'More public records')}</button>}
  </section>;
}

function ResultTable({title, records, columns, t}) {
  const [page, setPage] = useState(0);
  if (!records?.length) return null;
  const size = 40;
  const first = page * size;
  return <section className="public-result-table panel" aria-label={title}>
    <h2>{title}</h2>
    <div className="public-table-scroll"><table>
      <thead><tr>{columns.map(([label]) => <th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>{records.slice(first, first + size).map((row, index) => <tr key={first + index}>
        {columns.map(([label, render]) => <td key={label}>{render(row)}</td>)}
      </tr>)}</tbody>
    </table></div>
    {records.length > size && <div className="public-table-controls">
      <button className="secondary small" disabled={!page} onClick={() => setPage(page - 1)}>{t('上一页','Previous')}</button>
      <span>{first + 1}–{Math.min(first + size, records.length)} / {records.length}</span>
      <button className="secondary small" disabled={first + size >= records.length} onClick={() => setPage(page + 1)}>{t('下一页','Next')}</button>
    </div>}
  </section>;
}

export function PublicAnalysis({id, t, lang, enharmonic}) {
  const [report, setReport] = useState(null), [error, setError] = useState(null);
  useEffect(() => {
    const control = new AbortController();
    api('/public/analyses/' + id, 'GET', undefined, control.signal).then(setReport)
      .catch(err => {if (err.name !== 'AbortError') setError(err.status || 500);});
    return () => control.abort();
  }, [id]);
  const pitch = label => spelling(label, enharmonic) || '—';
  const time = label => [label, row => stamp(row.time, 2)];
  const range = [t('区间','Time range'), row => `${stamp(row.start, 2)} – ${stamp(row.end, 2)}`];
  const bpm = value => Number.isFinite(value) ? value.toFixed(1) : '—';
  return <main className="page public-report">
    <a className="text-button" href="#home"><ArrowLeft size={16}/>{t('返回公开记录', 'Back to public records')}</a>
    <div className="page-heading"><div><h1>{report?.title ?? t('公开识别结果','Public analysis')}</h1>
      {report && <p>{date(report.completed, lang)} · {report.detailed ? t('只读识别结果','Read-only analysis') : t('公开摘要','Public summary')}</p>}
    </div>{report && <VideoSource track={report} t={t}/>}</div>
    {error && <p role="alert" className="error-text">{error === 404 ? t('这条公开记录已移除或过期。','This public record was removed or has expired.') :
      t('暂时无法载入识别结果。','The analysis is temporarily unavailable.')}</p>}
    {!report && !error && <p role="status" className="subtle">{t('正在载入…','Loading…')}</p>}
    {report && <>
      <dl className="public-facts panel">
        {[[t('时长','Length'), stamp(report.duration)], [t('调性','Key'), pitch(report.key?.name)],
          ['BPM', bpm(report.bpm)], [t('拍号','Meter'), report.meter || '—']].map(([label,value]) =>
          <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl>
      {report.detailed && <>
        <ResultTable title={t('和弦进行','Chord progression')} records={report.chords} columns={[range,
          [t('和弦','Chord'), row => pitch(row.chord)], [t('级数','Degree'), row => row.roman_numeral || '—'],
          [t('构成音','Notes'), row => row.notes?.map(pitch).join(' ') || '—']]} t={t}/>
        <ResultTable title={t('调性区间','Key regions')} records={report.keys} columns={[range,
          [t('调性','Key'), row => pitch(row.name)], ['Camelot', row => row.camelot || '—']]} t={t}/>
        <ResultTable title={t('音乐结构','Musical structure')} records={report.structure} columns={[range,
          [t('段落','Section'), row => row.label]]} t={t}/>
        <ResultTable title={t('节拍','Beats')} records={report.rhythm?.beats} columns={[time(t('时间','Time')),
          [t('节拍','Beat'), row => row.beat], [t('小节','Bar'), row => row.bar ?? '—']]} t={t}/>
        <ResultTable title={t('速度变化','Tempo changes')} records={report.rhythm?.tempo_changes} columns={[time(t('时间','Time')),
          ['BPM', row => bpm(row.bpm)]]} t={t}/>
        <ResultTable title={t('MIDI 音符','MIDI notes')} records={report.notes} columns={[range,
          [t('音高','Pitch'), row => noteNames[row.pitch % 12] + (Math.floor(row.pitch / 12) - 1)],
          [t('力度','Velocity'), row => row.velocity]]} t={t}/>
      </>}
    </>}
  </main>;
}
