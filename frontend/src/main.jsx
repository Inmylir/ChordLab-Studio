import React, {useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {Activity, AudioLines, ChevronRight, Clock3, CloudUpload, FileAudio, Globe2,
        History, Layers3, LayoutGrid, LogOut, Plus, Radio, Settings2, ShieldCheck, SlidersHorizontal, Zap} from 'lucide-react';
import {api, download, uploadFile} from './api';
import {Workspace} from './workspace';
import {PublicAnalysis, RecentMusic} from './public';
import {VideoImportForm, VideoImportStatus} from './video';
import credits from './voicing/credits.txt?url&no-inline';
import {currentEngine, DropMark, Help, LocalPreview, ModeSelect, SearchBox, useSearchTerm} from './studio-tools';
import './styles.css';
import './studio.css';

const stages = {
  queued: ['等待分析', 'Queued'], preprocess: ['音频预处理', 'Preparing audio'], features: ['提取音频特征', 'Extracting features'],
  chords: ['识别和弦', 'Recognizing chords'], theory: ['分析节拍与调性', 'Analyzing rhythm and key'],
  separate: ['分离人声与伴奏', 'Separating stems'], stem_transcribe: ['转录分离声部', 'Transcribing stems'],
  transcribe: ['复调 MIDI 转录', 'Transcribing MIDI'], publish: ['生成结果', 'Saving results'], complete: ['已完成', 'Complete'],
  failed: ['失败', 'Failed'], cancelled: ['已取消', 'Cancelled'], running: ['分析中', 'Running'],
};

const messages = {
  AUTH_REQUIRED: ['当前浏览器会话已过期。', 'This browser session has expired.'], LOGIN_INVALID: ['用户名或密码不正确。', 'Invalid username or password.'],
  INVITE_INVALID: ['邀请码无效或已使用。', 'Invitation is invalid or used.'], USERNAME_INVALID: ['用户名可包含字母、数字、点、下划线和连字符。', 'Use letters, digits, dots, underscores or hyphens.'],
  USERNAME_TAKEN: ['用户名已被使用。', 'That username is taken.'],
  AUDIO_FORMAT_INVALID: ['文件内容与所选音频格式不符。', 'The file contents do not match this audio format.'],
  AUDIO_DECODE_FAILED: ['无法解码该音频。', 'The audio could not be decoded.'],
  NCM_INVALID: ['NCM 容器损坏或不完整。', 'The NCM container is damaged or incomplete.'],
  NCM_AUDIO_UNSUPPORTED: ['无法识别 NCM 内的 FLAC 或 MP3 音轨。', 'No recognizable FLAC or MP3 audio was found in the NCM file.'],
  CHORD_ENGINE_UNAVAILABLE: ['所选引擎暂不可用，请切回多窗口融合。','Engine unavailable. Select multi-window fusion.'],
  PLAYBACK_FAILED: ['无法播放原曲。请刷新页面重试，或切换到 MIDI 试听。','Could not play audio. Refresh the page or switch to MIDI playback.'],
  AUDIO_TOO_LONG: ['音频超过时长限制。', 'The audio exceeds the duration limit.'],
  VIDEO_AUDIO_EXPIRED: ['服务器暂存音频已过期。请重新提交原链接。', 'The cached source audio expired. Resubmit the original link.'],
  AUDIO_TOO_SHORT: ['音频至少需要 0.25 秒。', 'Audio must be at least 0.25 seconds long.'],
  UPLOAD_TOO_LARGE: ['文件超过上传限制。', 'The file exceeds the upload limit.'],
  FORMAT_UNSUPPORTED: ['请选择受支持的音频文件。', 'Choose a supported audio format.'],
  DISK_LOW: ['服务器磁盘空间不足。', 'The server is low on storage.'],
  STORAGE_QUOTA: ['已达到个人存储配额。', 'Your storage quota is full.'],
  RATE_LIMIT: ['操作太频繁，请稍后重试。', 'Too many requests. Try again shortly.'],
  MIDI_FAILED: ['本次 MIDI 转录失败，和弦结果可用。', 'MIDI transcription failed. Chord analysis is available.'],
  SEPARATION_UNAVAILABLE: ['当前服务器未启用音源分离。', 'Source separation is disabled on this server.'],
  SEPARATION_TOO_LONG: ['音频超过分轨时长上限。', 'The audio exceeds the separation duration limit.'],
  SEPARATION_FAILED: ['分轨失败，可继续使用原曲分析。', 'Separation failed. The original analysis is available.'],
  MULTITRACK_UNAVAILABLE: ['至少需要两个有音符的分轨。', 'At least two tracks with detected notes are required.'],
  MIDI_NO_NOTES: ['当前结果没有可导出的音符。', 'There are no notes to export.'],
  CHORD_INVALID: ['和弦写法无效，例如 Am7 或 C/E。', 'Enter a chord such as Am7 or C/E.'],
  CHORD_OVERLAP: ['和弦时间段不能重叠。', 'Chord regions cannot overlap.'],
  TIME_RANGE_INVALID: ['请检查时间范围。', 'Check the time range.'],
  REVISION_CONFLICT: ['另一个窗口已保存，重新打开该项目再编辑。', 'Another tab saved changes. Reopen the project before editing.'],
  NETWORK: ['网络连接中断。可继续上传。', 'Network interrupted. You can resume the upload.'],
  JOB_ACTIVE: ['请先取消正在运行的任务。', 'Cancel the active job first.'],
  QUEUE_LIMIT: ['你的任务队列已满。', 'Your analysis queue is full.'],
  GUEST_QUEUE_LIMIT: ['访客分析队列已满，请稍后继续。', 'The guest queue is full. Try again shortly.'],
  GUEST_STORAGE_FULL: ['访客存储暂时已满，请稍后再试。', 'Guest storage is full. Try again shortly.'],
  ACCOUNT_REQUIRED: ['此操作需使用已有账号。', 'An account is required for this operation.'],
};

const modes = [
  {id: 'quick', Icon: Zap, title: ['快速', 'Quick'], desc: ['和弦、调性与节拍，不转录 MIDI', 'Chords, key and beat without MIDI']},
  {id: 'standard', Icon: AudioLines, title: ['标准', 'Standard'], desc: ['完整分析与复调转录', 'Full analysis and polyphonic MIDI']},
  {id: 'high', Icon: Layers3, title: ['高精度', 'High detail'], desc: ['和声预处理与低音辅助', 'Harmonic processing and bass cues']},
];
const kind = {
  wav: 'WAV', mp3: 'MP3', flac: 'FLAC', m4a: 'M4A', mp4: 'MP4', aac: 'AAC', ogg: 'OGG', aif: 'AIFF', aiff: 'AIFF', ncm: 'NCM',
};
const acceptedFiles = Object.keys(kind).map(ext => `.${ext}`).join(',');
const modeName = (name, lang) => modes.find(m => m.id === name)?.title[lang] || name;
const date = (value, lang) => new Intl.DateTimeFormat(lang ? 'en' : 'zh-CN', {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'}).format(new Date(value * 1000));
const size = bytes => bytes >= 1024 ** 2 ? (bytes / 1024 ** 2).toFixed(1) + ' MB' : Math.max(1, Math.round(bytes / 1024)) + ' KB';

function App() {
  const [lang, setLang] = useState(() => localStorage.getItem('chordlab-lang') === 'en' ? 1 : 0);
  const t = (zh, en) => lang ? en : zh;
  const [user, setUser] = useState(undefined);
  const [page, setPage] = useState(() => location.hash.slice(1) || 'home');
  const [mode, setMode] = useState(() => localStorage.getItem('chordlab-mode') || 'standard');
  const [enharmonic, setEnharmonic] = useState(() => localStorage.getItem('chordlab-spelling') || 'sharp');
  const [speed, setSpeed] = useState(() => Number(localStorage.getItem('chordlab-speed') || 1));
  const [engine, setEngine] = useState(() => currentEngine(localStorage.getItem('chordlab-engine')));
  const [smooth, setSmooth] = useState(() => localStorage.getItem('chordlab-smooth') !== 'off');
  const [caps, setCaps] = useState(null);
  const [health, setHealth] = useState(null);
  const [history, setHistory] = useState([]);
  const [moreHistory, setMoreHistory] = useState(false);
  const [filter,setFilter]=useState('');
  const query=useSearchTerm(filter);
  const revision=useRef(0);
  const [file, setFile] = useState(null);
  const [uploadedId, setUploadedId] = useState(null);
  const [message, setMessage] = useState('');
  const [drop, setDrop] = useState(false);
  const [progress, setProgress] = useState(null);
  const [paused, setPaused] = useState(false);
  const [invite, setInvite] = useState('');
  const [adminJobs, setAdminJobs] = useState(null);
  const [register, setRegister] = useState(false);
  const [authBusy, setAuthBusy] = useState(false);
  const controller = useRef(null);
  const fileInput = useRef(null);
  const describeError = code => messages[code]?.[lang] || code;
  const notify = error => setMessage(describeError(error.message));
  const navigate = value => { location.hash = value; setMessage(''); setPage(value); };
  const labelStage = value => stages[value]?.[lang] || value;
  const importId = /^import\/[a-f0-9]{32}$/.test(page) ? page.split('/')[1] : null;
  const settingsPage = page === 'settings';
  const historyPage = page === 'history';
  const jobId = /^project\/[a-f0-9]{32}$/.test(page) ? page.split('/')[1] : null;
  const publicId = /^public\/[a-f0-9]{32}$/.test(page) ? page.split('/')[1] : null;

  useEffect(() => {
    const onHash = () => setPage(location.hash.slice(1) || 'home');
    window.addEventListener('hashchange', onHash);
    const resolveSession = session => setUser(current => current === undefined ? session : current);
    api('/auth/me').then(resolveSession).catch(() => resolveSession(null));
    const poll = () => {
      api('/system/capabilities').then(setCaps).catch(() => {});
      api('/system/health').then(setHealth).catch(() => setHealth(null));
    };
    poll();
    const timer = setInterval(poll, 16000);
    return () => { window.removeEventListener('hashchange', onHash); clearInterval(timer); };
  }, []);
  useEffect(() => { document.documentElement.lang = lang ? 'en' : 'zh-CN'; localStorage.setItem('chordlab-lang', lang ? 'en' : 'zh'); }, [lang]);
  useEffect(() => {localStorage.setItem('chordlab-mode', mode);}, [mode]);
  useEffect(() => {localStorage.setItem('chordlab-spelling', enharmonic);}, [enharmonic]);
  useEffect(() => {localStorage.setItem('chordlab-smooth', smooth ? 'on' : 'off');}, [smooth]);
  useEffect(() => {localStorage.setItem('chordlab-speed', String(speed));}, [speed]);
  useEffect(() => {localStorage.setItem('chordlab-engine', engine);}, [engine]);

  const refresh = async (offset = 0, signal) => {
    const current=++revision.current;
    try {
      const rows = (await api('/history?limit=25&offset=' + offset+'&q='+encodeURIComponent(query), 'GET', undefined, signal)).items;
      if (signal?.aborted || current!==revision.current) return;
      setHistory(old => offset ? [...old, ...rows] : rows);
      setMoreHistory(rows.length === 25);
    } catch (error) {
      if (signal?.aborted) return;
      if (error.status === 401) setUser(null);
      else notify(error);
    }
  };
  useEffect(() => {
    if (!user) return;
    const control = new AbortController();
    refresh(0, control.signal);
    return () => control.abort();
  }, [user, page, query]);

  function choose(next) {
    if (!next || controller.current) return;
    const suffix = next.name.split('.').pop().toLowerCase();
    if (!kind[suffix]) return notify(new Error('FORMAT_UNSUPPORTED'));
    if (!next.size || next.size > (caps?.max_bytes ?? 500 * 1024 ** 2)) return notify(new Error('UPLOAD_TOO_LARGE'));
    setFile(next);
    setUploadedId(null);
    setPaused(false);
    setProgress(null);
    setMessage('');
  }

  async function prepareUpload(signal) {
    if (user) return;
    const start = () => api('/auth/guest', 'POST', undefined, signal);
    const session = await (navigator.locks ? navigator.locks.request('chordlab-guest', {signal}, start) : start());
    setUser(session);
  }

  async function submit() {
    if (!file || controller.current) return;
    const active = new AbortController();
    controller.current = active;
    setMessage('');
    setPaused(false);
    setProgress(0);
    try {
      await prepareUpload(active.signal);
      const uploadId = await uploadFile(file, active.signal, setProgress, setUploadedId);
      const job = await api('/analysis', 'POST', {upload_id: uploadId, mode, smooth, engine: currentEngine(engine,caps)}, active.signal);
      setFile(null);
      setUploadedId(null);
      setProgress(null);
      navigate('project/' + job.id);
    } catch (error) {
      if (error.status === 401) setUser(null);
      if (error.name !== 'AbortError') notify(error);
      setPaused(true);
    } finally {controller.current = null;}
  }

  async function clearUpload() {
    if (controller.current) {controller.current.abort(); return;}
    try {
      if (uploadedId) await api('/uploads/' + uploadedId, 'DELETE');
      setFile(null);
      setUploadedId(null);
      setPaused(false);
      setProgress(null);
    } catch (error) {notify(error);}
  }

  async function signIn(event) {
    event.preventDefault();
    if (authBusy) return;
    setAuthBusy(true);
    const body = Object.fromEntries(new FormData(event.currentTarget));
    setMessage('');
    try {
      const account = await api('/auth/' + (register ? 'register' : 'login'), 'POST', body);
      setHistory([]); setInvite(''); setAdminJobs(null); setUser(account);
    }
    catch (error) {notify(error);}
    finally {setAuthBusy(false);}
  }

  async function logout() {
    try {
      await api('/auth/logout', 'POST');
      setUser(await api('/auth/me').catch(() => null));
      setHistory([]); setInvite(''); setAdminJobs(null); navigate('home');
    }
    catch (error) {notify(error);}
  }

  async function rerun(job) {
    try {const next = await api('/analysis/' + job.id + '/retry', 'POST'); navigate('project/' + next.id);}
    catch (error) {notify(error);}
  }

  async function remove(job) {
    if (!window.confirm(t('删除这条分析及其编辑记录？', 'Delete this analysis and its edit history?'))) return;
    try {await api('/analysis/' + job.id, 'DELETE'); refresh();}
    catch (error) {notify(error);}
  }

  async function removeAllAnalyses() {
    if (!window.confirm(t('永久删除此账号的所有上传、分析和编辑记录？', 'Permanently delete all uploads, analyses and edits for this account?'))) return;
    try {
      await api('/auth/data', 'DELETE');
      setHistory([]);
      setMoreHistory(false);
      setMessage(t('分析数据已删除。', 'Analysis data deleted.'));
    } catch (error) {notify(error);}
  }

  async function saveRetention(event) {
    event.preventDefault();
    const days = Number(new FormData(event.currentTarget).get('days'));
    try {
      const saved = await api('/auth/retention', 'PATCH', {days});
      setUser({...user, ...saved});
      setMessage(t('保留周期已保存。', 'Retention saved.'));
    } catch (error) {notify(error);}
  }

  async function adminAction(path, method, payload) {
    try {
      const result = await api('/admin/' + path, method, payload);
      if (path === 'invites') setInvite(result.invite);
      if (path === 'jobs') setAdminJobs(result.items);
      if (path === 'limits') {
        setCaps(await api('/system/capabilities'));
        setMessage(t('系统限制已保存。', 'System limits saved.'));
      }
    } catch (error) {notify(error);}
  }

  return <div className={'shell' + (publicId || (jobId && user) ? ' has-workspace' : '')}>
    <header className="app-header">
      <a href="#home" className="brand">
        <span className="brand-mark" aria-hidden="true"><AudioLines size={23} strokeWidth={2.6}/></span>
        <span className="brand-copy"><span>ChordLab <strong>Studio</strong></span><span className="brand-author" lang="en">By Inmylir</span></span>
      </a>
      <nav className="primary-nav" aria-label={t('主导航', 'Main navigation')}>
        <a className={!historyPage && !settingsPage ? 'active' : ''} href="#home"><LayoutGrid size={16}/>{t('工作台','Studio')}</a>
        <a className={historyPage ? 'active' : ''} href="#history"><History size={16}/>{t('历史记录','History')}</a>
        <a className={settingsPage ? 'active' : ''} href="#settings"><Settings2 size={16}/>{t('设置','Settings')}</a>
      </nav>
      <div className="head-right">
        <span className="system"><i className={health?.worker === 'ready' ? 'live' : ''}/>{health?.worker === 'ready' ? t('分析服务在线', 'Worker online') : t('等待分析服务', 'Worker unavailable')}</span>
        <button className="flat-icon lang" onClick={() => setLang(1 - lang)} aria-label={t('切换到英文','Switch to Chinese')}><Globe2 size={16}/>{lang ? '中文' : 'EN'}</button>
        {user && !user.guest && <button className="avatar" title={t('退出登录','Sign out')} aria-label={t('退出登录','Sign out')} onClick={logout}>{user.username.slice(0, 2).toUpperCase()}</button>}
      </div>
    </header>
    {publicId ? <PublicAnalysis key={publicId} id={publicId} {...{t, enharmonic, speed, notify}}/> : jobId && user ?
      <Workspace key={jobId} {...{jobId, t, lang, enharmonic, speed, labelStage, notify, navigate, describeError}} separation={{available:!user.guest&&caps?.separation,max_seconds:caps?.separation_max_seconds}}/>
      : <main className={settingsPage||jobId?"page":"page library"}>
        {message && <div className="notice" role="alert">{message}<button onClick={() => setMessage('')} aria-label={t('关闭','Dismiss')}>×</button></div>}
        {jobId ? <section className="panel job-progress">
          <h1>{t('分析项目','Analysis project')}</h1>
          {user === undefined ? <p role="status">{t('正在加载…','Loading…')}</p> : <>
            <p>{t('此浏览器没有该项目的有效会话。','This browser has no active session for this project.')}</p>
            <a className="secondary" href="#home">{t('返回工作台','Back to studio')}</a>
          </>}
        </section> : importId && user && !user.guest ? <VideoImportStatus id={importId} {...{navigate,t}}/> : settingsPage ? <>
          <div className="page-heading"><div><h1>{t('工作台设置','Studio settings')}</h1><p>{t('自定义分析和播放首选项。','Set your analysis and playback preferences.')}</p></div></div>
          <div className="settings-grid">
            <section className="panel settings-panel"><h2><SlidersHorizontal size={19}/>{t('分析首选项','Analysis preferences')}</h2>
              <label>{t('默认分析模式','Default mode')}<select value={mode} onChange={e => setMode(e.target.value)}>{modes.map(m => <option key={m.id} value={m.id}>{m.title[lang]}</option>)}</select></label>
              <ModeSelect {...{t,caps,engine,setEngine}}/>
              <label className="check-label"><input type="checkbox" checked={smooth} onChange={e => setSmooth(e.target.checked)}/>{t('启用和弦时序平滑','Smooth chord boundaries')}</label>
              <label>{t('升降号偏好','Accidental spelling')}<select value={enharmonic} onChange={e => setEnharmonic(e.target.value)}><option value="sharp">♯</option><option value="flat">♭</option></select></label>
              <label>{t('默认播放速度','Default speed')}<select value={speed} onChange={e => setSpeed(Number(e.target.value))}>{[.5,.75,1,1.25,1.5,2].map(v => <option key={v}>{v}</option>)}</select></label>
              <a className="subtle" href={credits} target="_blank" rel="noopener noreferrer">{t('钢琴与吉他采样来源','Piano and guitar sample credits')}</a>
            </section>
            <section className="panel settings-panel"><h2><ShieldCheck size={19}/>{t('数据保留','Data retention')}</h2>
              {user && !user.guest ? <form onSubmit={saveRetention}><label>{t('分析保留天数','Keep analyses for (days)')}<input name="days" type="number" min="1" max="365" defaultValue={user.retention_days}/></label><button className="secondary">{t('保存','Save')}</button></form> : <p className="subtle">{t('访客项目保留 24 小时，历史记录仅在此浏览器可用。','Guest projects are kept for 24 hours. History is available in this browser.')}</p>}
              {user && <button className="secondary" onClick={removeAllAnalyses}>{t('删除我的全部分析数据','Delete all my analysis data')}</button>}
              {user && !user.guest && <><div className="set-divider"/><button className="secondary" onClick={logout}><LogOut size={15}/>{t('退出登录','Sign out')}</button></>}
            </section>
            {(!user || user.guest) && <details className="panel settings-panel account-panel">
              <summary>{t('使用已有账号','Use an existing account')}</summary>
              <form onSubmit={signIn}>
                <label>{t('用户名','Username')}<input name="username" autoComplete="username" minLength="3" maxLength="64" required /></label>
                <label>{t('密码','Password')}<input name="password" type="password" autoComplete={register ? 'new-password' : 'current-password'} minLength={register ? 12 : 1} required /></label>
                {register && <label>{t('邀请码','Invitation code')}<input name="invite" autoComplete="off" required /></label>}
                <button className="primary" disabled={authBusy}>{register ? t('注册','Register') : t('登录','Sign in')}<ChevronRight size={17}/></button>
              </form>
              <button className="text-button" onClick={() => {setRegister(!register); setMessage('');}}>{register ? t('已有账号，返回登录','Back to sign in') : t('我有邀请码','I have an invitation')}</button>
            </details>}
            {user?.admin && <section className="panel settings-panel"><h2><ShieldCheck size={19}/>{t('管理员','Administration')}</h2>
              <div className="inline-wrap"><button className="secondary" onClick={() => adminAction('invites', 'POST')}>{t('生成邀请码','Create invitation')}</button>
              <button className="secondary" onClick={() => adminAction('jobs', 'GET')}>{t('任务队列','Task queue')}</button></div>
              {invite && <label>{t('一次性邀请码（7 天有效）','Single-use invitation (7 days)')}<input readOnly value={invite} onFocus={e => e.target.select()}/></label>}
              <form onSubmit={e => {e.preventDefault(); const body = Object.fromEntries(new FormData(e.currentTarget)); adminAction('limits','PATCH', Object.fromEntries(Object.entries(body).map(([k,v]) => [k, Number(v)])));}}>
                <label>{t('上传上限 (MB)','Upload cap (MB)')}<input name="max_mb" type="number" min="1" max="2000" defaultValue={Math.round((caps?.max_bytes || 524288000) / 1048576)}/></label>
                <label>{t('时长上限（秒）','Duration cap (seconds)')}<input name="max_seconds" type="number" min="1" max="3600" defaultValue={caps?.max_seconds || 1800}/></label>
                <label>{t('用户配额 (MB)','User quota (MB)')}<input name="quota_mb" type="number" min="1" max="20000" defaultValue={2048}/></label>
                <label>{t('链接音频缓存上限（MiB）','Video audio cache cap (MiB)')}<input name="video_storage_mb" type="number" min="0" max="20000" defaultValue={Math.round((caps?.video_storage_bytes ?? 536870912) / 1048576)}/></label>
                <button className="secondary">{t('保存限制','Save limits')}</button>
              </form>
              {adminJobs?.map(job => <div className="inline-wrap" key={job.id}><span>{job.filename} · {labelStage(job.stage)}</span>{['running','queued'].includes(job.state) && <button className="secondary" onClick={async () => {try {await api('/analysis/' + job.id + '/cancel','POST'); adminAction('jobs','GET');} catch (e) {notify(e);}}}>{t('取消','Cancel')}</button>}</div>)}
            </section>}
          </div>
        </> : <>
          {!historyPage && <div className="page-heading">
            <div><h1>{t('分析一首音乐','Analyze a track')}</h1>
              <p>{t('识别和弦、调性与节拍，在同一条时间轴上试听和编辑 MIDI。','Find chords, key and tempo. Listen and edit MIDI on one timeline.')}</p></div>
            <Help t={t}/>
          </div>}
          {!historyPage && <div className="upload-grid">
            <section className="panel upload-panel">
              <div className="upload-heading"><h2><CloudUpload size={19}/>{t('上传音频或 MP4','Upload audio or MP4')}</h2>
                <span>{size(caps?.max_bytes ?? 524288000).replace('.0 MB',' MB')} · {(caps?.max_seconds ?? 1800) / 60} {t('分钟以内','min max')}</span>
              </div>
              <div className={'dropzone' + (drop ? ' dropping' : '') + (file?' has-file':'')}
                onDragOver={e=>{e.preventDefault();setDrop(true);}} onDragLeave={()=>setDrop(false)}
                onDrop={e=>{e.preventDefault();setDrop(false);choose(e.dataTransfer.files[0]);}}
                onClick={e=>{if (!file && !e.target.closest('button,input')) fileInput.current.click();}}>
                <input ref={fileInput} type="file" hidden accept={acceptedFiles} onChange={e => {choose(e.target.files[0]); e.target.value = '';}}/>
                {!file ? <>
                  <DropMark/>
                  <h3>{drop?t('松开以选择文件','Release to select'):t('将文件拖放到这里','Drop your file here')}</h3>
                  <button className="primary" onClick={()=>fileInput.current.click()}><Plus size={17}/>{t('选择文件','Choose file')}</button>
                </> : <>
                  <div className="file-choice"><span className="file-icon"><FileAudio size={21}/></span><div>
                    <h3 title={file.name}>{file.name}</h3><p>{size(file.size)} · {file.name.split('.').pop().toUpperCase()}</p>
                  </div></div>
                  <LocalPreview key={[file.name,file.size,file.lastModified].join('/')} file={file} busy={!!controller.current} t={t} limit={caps?.max_seconds??1800}/>
                  {progress !== null && <div className="progress-upload"><progress aria-label={t('上传进度','Upload progress')} max="1" value={progress}/><span>{Math.floor(progress * 100)}%</span></div>}
                  <div className="inline-wrap">
                    {!controller.current && <button className="primary" onClick={submit}><Activity size={17}/>{paused ? t('继续上传','Resume upload') : t('开始分析','Start analysis')}</button>}
                    <button className="secondary" onClick={clearUpload}>{controller.current ? t('暂停上传','Pause upload') : t('移除文件','Remove file')}</button>
                  </div>
                </>}
              </div>
              <div className="formats">{[...new Set(Object.values(kind))].map(x => <span key={x}>{x}</span>)}</div>
              <p className="publication-note"><Globe2 size={14}/>{t('文件名和分析结果会公开，原始音频只有你能访问。',
                'The file name and results are public. Only you can access the audio.')}</p>
            </section>
            <section className="panel mode-panel"><h2><SlidersHorizontal size={19}/>{t('分析模式','Analysis mode')}</h2>
              <div role="radiogroup" aria-label={t('分析模式','Analysis mode')} className="modes">
                {modes.map(({id, Icon, title, desc}) => <button type="button" role="radio" aria-checked={mode === id} key={id} className={'mode-card' + (mode === id ? ' mode-active' : '')} onClick={() => setMode(id)}>
                  <span className="mode-icon"><Icon size={19}/></span><span className="mode-text"><strong>{title[lang]}</strong><small>{desc[lang]}</small></span><span className="mode-radio"/>
                </button>)}
              </div>
              <ModeSelect {...{t,caps,engine,setEngine}}/>
              <p className="private-note"><ShieldCheck size={15}/>{!user || user.guest ? t('访客项目保留 24 小时，请及时导出。','Guest analyses are available in this browser for 24 hours.') : t('音频在自己的服务器上处理。','Audio is processed on your server.')}</p>
            </section>
          </div>}
          {!historyPage && user && !user.guest && <VideoImportForm engine={currentEngine(engine,caps)} {...{caps,mode,smooth,navigate,t}}/>}
          <div className={historyPage?'records':'records split-records'}>
          <section className="history" aria-label={t('分析记录','Analysis history')}>
            <div className="section-head"><h2><History size={20}/>{historyPage ? t('分析历史','Analysis history') : t('最近分析','Recent analyses')}</h2>
            {historyPage ? <button className="secondary" onClick={() => navigate('home')}><Plus size={15}/>{t('新建分析','New analysis')}</button> : <a className="text-button" href="#history">{t('全部记录','View history')}<ChevronRight size={16}/></a>}</div>
            <SearchBox value={filter} onChange={setFilter} label={t('搜索我的文件','Search my files')}/>
            {!history.length && query ? <div className="panel empty"><strong>{t('未找到匹配的文件','No files found')}</strong><button className="text-button" onClick={()=>setFilter('')}>{t('清除搜索','Clear search')}</button></div> :
              !history.length ? <div className="panel empty"><span><FileAudio size={21}/></span><strong>{t('暂无分析记录','No analyses yet')}</strong><p>{t('上传音频后，分析任务会出现在这里。','Once you upload audio, your analyses will appear here.')}</p></div> :
              <div className="panel rows">{(historyPage?history:history.slice(0,5)).map(job => <div className="history-row" key={job.id}>
                <button className="file-row" onClick={() => navigate('project/' + job.id)}><span className="file-icon"><FileAudio size={18}/></span><span><strong title={job.filename}>{job.filename}</strong><small>{size(job.size)} · {modeName(job.options.mode, lang)}</small></span></button>
                <span className="date"><Clock3 size={13}/>{date(job.created, lang)}</span>
                <span className={'status ' + job.state}><i/>{labelStage(job.stage)}</span>
                {historyPage && !['queued','running'].includes(job.state) && <div className="row-actions">
                  {job.state === 'complete' && <button onClick={() => download(job.id, {format:'zip'}).catch(notify)}>{t('下载','Download')}</button>}
                  <button onClick={() => rerun(job)}>{t('重新分析','Analyze again')}</button><button onClick={() => remove(job)}>{t('删除','Delete')}</button>
                </div>}
              </div>)}</div>}
            {historyPage && moreHistory && <button className="secondary more" onClick={() => refresh(history.length)}>{t('更多记录','More analyses')}</button>}
          </section>
          {!historyPage && <RecentMusic {...{t,enharmonic}} formatDate={value=>date(value,lang)}/>}
          </div>
          <footer className="page-footer"><span><AudioLines size={17}/>ChordLab Studio</span><span><Radio size={14}/>{t('音乐分析工作站','Music analysis studio')}</span></footer>
        </>}
      </main>}
    {(publicId || (jobId && user)) && message && <div className="notice toast" role="alert">{message}<button onClick={() => setMessage('')} aria-label={t('关闭','Dismiss')}>×</button></div>}
  </div>;
}

createRoot(document.getElementById('root')).render(<App/>);
