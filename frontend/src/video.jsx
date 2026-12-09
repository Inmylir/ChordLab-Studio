import React, {useEffect, useState} from 'react';
import {AudioLines, ChevronRight, Clock3, Link, LoaderCircle} from 'lucide-react';
import {api} from './api';

const messages = {
  VIDEO_URL_UNSUPPORTED: ['请输入支持的公开视频链接。', 'Enter a supported public video URL.'],
  VIDEO_IMPORT_DISABLED: ['服务器尚未开启链接分析。', 'Video import is disabled on this server.'],
  VIDEO_STORAGE_FULL: ['暂存空间已满，暂停抓取。已暂存的音频清理后会自动恢复。', 'Temporary storage is full. Imports resume when space is released.'],
  VIDEO_PROVIDER_RATE_LIMIT: ['来源网站限制了当前服务器的请求频率。', 'The source is rate-limiting this server.'],
  VIDEO_PROVIDER_BLOCKED: ['来源网站拒绝了当前服务器的访问。', 'The source denied access from this server.'],
  VIDEO_LOGIN_REQUIRED: ['来源网站要求登录或验证。', 'The source requires sign-in or verification.'],
  VIDEO_TOO_LARGE: ['源音频超过抓取大小限制。', 'The source audio exceeds the import size limit.'],
  VIDEO_TOO_LONG: ['视频超过允许的分析时长。', 'This video exceeds the analysis duration limit.'],
  VIDEO_UNAVAILABLE: ['平台未提供可播放的公开音频，或拒绝当前服务器访问。', 'The platform did not provide public audio or blocked access from this server.'],
  VIDEO_LIVE_UNSUPPORTED: ['请选择已结束且可回放的视频。', 'Choose a recorded video that is available for playback.'],
  VIDEO_NO_AUDIO: ['视频没有可用的音轨。', 'This video has no usable audio track.'],
  VIDEO_DECODE_FAILED: ['源音轨无法解码。', 'Could not decode the source audio.'],
  VIDEO_TIMEOUT: ['抓取超时，请稍后重试。', 'The fetch timed out. Try again later.'],
  VIDEO_QUEUE_LIMIT: ['你的链接分析队列已满。', 'Your video import queue is full.'],
  VIDEO_EXTRACTOR_BUSY: ['提取器繁忙，请稍后重试。', 'The extractor is busy. Try again shortly.'],
  VIDEO_INTERRUPTED: ['抓取中断，请重新提交。', 'The fetch was interrupted. Submit the link again.'],
  DISK_LOW: ['服务器剩余磁盘空间不足。', 'The server is low on disk space.'],
  STORAGE_QUOTA: ['已达到个人存储配额。', 'Your personal storage quota is full.'],
};

function videoError(t, code) {
  const text = messages[code];
  return text ? t(...text) : t('无法导入视频。', 'Could not import the video.');
}

export function VideoImportForm({caps, mode, smooth, navigate, t}) {
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const blocked = caps?.video_storage_full;
  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    const fields = new FormData(event.currentTarget);
    // Platform share widgets often copy a short message together with the URL.
    const raw = String(fields.get('url')).trim();
    const url = raw.match(/https:\/\/[^\s<>"，。]+/)?.[0] ?? raw;
    setError('');
    setBusy(true);
    try {
      const result = await api('/video-imports', 'POST', {url, mode, smooth, publish: fields.has('publish')});
      navigate('import/' + result.id);
    } catch (err) {setError(err.message);}
    finally {setBusy(false);}
  }
  return <section className="panel video-panel">
    <h2><Link size={19}/>{t('从视频链接分析', 'Analyze a video link')}</h2>
    <form onSubmit={submit}>
      <label>{t('公开视频链接', 'Public video URL')}
        <input name="url" inputMode="url" placeholder="https://…" maxLength="1024" required/>
      </label>
      <button className="primary" disabled={busy || !caps?.video_import}><AudioLines size={17}/>{t('提取音频并分析', 'Extract and analyze')}</button>
      <label className="check-label video-publish"><input type="checkbox" name="publish" defaultChecked/>
        {t('将标题、来源和识别摘要列入公开最近识别', 'List the title, source and analysis summary publicly')}
      </label>
    </form>
    <p className="subtle">{t('支持 YouTube、哔哩哔哩、Wikimedia Commons 和 Blender Video 公开链接。请提交你有权处理的音频。服务器暂存 6 小时。',
      'Supports public links from YouTube, Bilibili, Wikimedia Commons and Blender Video. Submit audio you have permission to process. Source audio is kept for six hours.')}</p>
    {(error || blocked) && <p role="status" className="error-text">{videoError(t, error || 'VIDEO_STORAGE_FULL')}</p>}
  </section>;
}

export function VideoImportStatus({id, navigate, t}) {
  const [task, setTask] = useState(null), [error, setError] = useState(''), [cancelling, setCancelling] = useState(false);
  useEffect(() => {
    const control = new AbortController();
    let timer;
    const poll = async () => {
      try {
        const row = await api('/video-imports/' + id, 'GET', undefined, control.signal);
        if (control.signal.aborted) return;
        setTask(row);
        if (row.analysis_id) {navigate('project/' + row.analysis_id); return;}
        if (['queued', 'fetching'].includes(row.state)) timer = setTimeout(poll, 1500);
      } catch (err) {
        if (!control.signal.aborted) setError(err.message);
      }
    };
    poll();
    return () => {control.abort(); clearTimeout(timer);};
  }, [id]);
  const active = !error && (!task || ['queued', 'fetching'].includes(task.state));
  const stage = task?.state;
  const creatorPage = {bilibili:'https://member.bilibili.com/platform/home', youtube:'https://studio.youtube.com/'}[task?.provider];
  const sourceRequiresAction = ['VIDEO_LOGIN_REQUIRED','VIDEO_PROVIDER_BLOCKED','VIDEO_PROVIDER_RATE_LIMIT'].includes(task?.error);
  async function cancel() {
    setCancelling(true);
    try {await api('/video-imports/' + id, 'DELETE'); navigate('home');}
    catch (err) {setError(err.message); setCancelling(false);}
  }
  return <section className="panel job-progress">
    <h1>{t('视频链接分析', 'Video link analysis')}</h1>
    <p role="status" className="job-state">
      {active && <LoaderCircle className="spinner" size={17}/>}
      {error || stage === 'failed' ? videoError(t, error || task.error) :
        stage === 'fetching' ? t('正在提取音频', 'Extracting audio') :
        stage === 'cancelled' || stage === 'cancelling' ? t('抓取已取消', 'Import cancelled') :
        t('等待抓取', 'Waiting to fetch')}
    </p>
    {sourceRequiresAction && <p className="subtle">{t('可上传你有权处理的音频或 MP4。自有视频可在平台创作后台查看可用的导出选项。',
      'Upload audio or an MP4 you have permission to use. For your own videos, check the platform’s creator tools for export options.')}
      {creatorPage && <> <a href={creatorPage} target="_blank" rel="noopener noreferrer">{t('打开官方创作后台','Open creator tools')}</a></>}
    </p>}
    {active ? <button className="secondary" disabled={!task || cancelling} onClick={cancel}>{t('取消抓取', 'Cancel import')}</button> :
      <button className="secondary" onClick={() => navigate('home')}>{t('返回工作台', 'Back to studio')}</button>}
  </section>;
}

export function RecentMusic({t, lang}) {
  const [tracks, setTracks] = useState(null);
  const [unavailable, setUnavailable] = useState(false);
  useEffect(() => {
    const control = new AbortController();
    api('/public/recent', 'GET', undefined, control.signal).then(result => setTracks(result.items))
      .catch(error => {if (error.name !== 'AbortError') setUnavailable(true);});
    return () => control.abort();
  }, []);
  const date = value => new Intl.DateTimeFormat(lang ? 'en' : 'zh-CN', {dateStyle: 'medium', timeStyle: 'short'}).format(value * 1000);
  return <section className="public-recent panel" aria-label={t('公开最近识别', 'Recently identified music')}>
    <h2><Clock3 size={18}/>{t('公开最近识别', 'Recently identified music')}</h2>
    {unavailable ? <p className="subtle">{t('暂时无法载入。', 'Temporarily unavailable.')}</p> : tracks === null ?
      <p className="subtle" role="status">{t('正在载入…', 'Loading…')}</p> : !tracks.length ?
      <p className="subtle">{t('暂无公开识别记录。', 'No public analyses yet.')}</p> :
      <ul>{tracks.map((track, index) => <li key={track.completed + '-' + index}>
        <div><strong>{track.title}</strong><small>{[track.key?.name, Number.isFinite(track.bpm) && Math.round(track.bpm) + ' BPM',
          date(track.completed)].filter(Boolean).join(' · ')}</small></div>
        {track.url && <a href={track.url} target="_blank" rel="noopener noreferrer"
          aria-label={t('打开视频来源', 'Open video source')}><ChevronRight size={17}/></a>}
      </li>)}</ul>}
  </section>;
}
