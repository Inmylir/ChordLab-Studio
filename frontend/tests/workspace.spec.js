import {test, expect} from '@playwright/test';
import {readFileSync} from 'node:fs';
import path from 'node:path';

test('records, edits and shares chord and MIDI analysis from real audio', async ({page,browser},info) => {
  const sample=process.env.CHORDLAB_E2E_AUDIO;
  const errors=[];
  page.on('pageerror',err=>errors.push(err.message));
  await page.addInitScript(() => {
    const Context=window.AudioContext || window.webkitAudioContext;
    const create=Context.prototype.createBufferSource;
    const connect=AudioNode.prototype.connect;
    window.previewStarts=[];
    Context.prototype.createBufferSource=function () {
      const source=create.call(this);
      const start=source.start.bind(source);
      source.start=(at, offset, duration)=>{
        start(at, offset, duration);
        const first=Math.round(source.buffer.duration)===39 ? 48 : 40;
        window.previewStarts.push({pitch:first+offset+12*Math.log2(source.playbackRate.value),at,first});
      };
      return source;
    };
    AudioNode.prototype.connect=function (node,...ports) {
      if (node===this.context.destination) {
        window.previewSignal=this.context.createAnalyser();
        connect.call(this,window.previewSignal);
        connect.call(window.previewSignal,node,...ports);
        return node;
      }
      return connect.call(this,node,...ports);
    };
  });
  if (info.project.name==='Chromium desktop') {
    await page.addInitScript(()=> {
      if (!localStorage.getItem('chordlab-engine')) localStorage.setItem('chordlab-engine','chordnet-2e1d-int8');
    });
  }
  await page.goto('/');
  await expect(page.getByText('By Inmylir',{exact:true})).toBeVisible();
  await expect(page.getByLabel('密码')).toHaveCount(0);
  await expect(page.getByRole('heading',{name:'分析一首音乐'})).toBeVisible();
  await page.getByRole('button',{name:'操作帮助'}).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toBeHidden();
  const selector=page.getByLabel('和弦识别引擎');
  await expect(selector).toHaveValue('multiview');
  await expect.poll(()=>page.evaluate(()=>localStorage.getItem('chordlab-engine'))).toBe('multiview');
  expect(await selector.locator('option').evaluateAll(items=>items.map(n=>n.value))).toEqual(['multiview','electronic','electronic-short']);
  if (info.project.name==='Chromium desktop') {
    await selector.selectOption('electronic-short');
    await page.getByRole('link',{name:'设置',exact:true}).click();
    await expect(selector).toHaveValue('electronic-short');
    await selector.selectOption('multiview');
    await page.getByRole('link',{name:'工作台',exact:true}).click();
    await expect(selector).toHaveValue('multiview');
  }
  await page.screenshot({path:info.outputPath('home.png')});
  const name=info.project.name.replaceAll(' ','-')+'-'+path.basename(sample);
  const mimeType=sample.toLowerCase().endsWith('.flac')?'audio/flac':'audio/wav';
  if (info.project.name==='Chromium desktop') {
    const audio=readFileSync(sample);
    const transfer=await page.evaluateHandle(({bytes,name,mimeType}) => {
      const data=new DataTransfer();
      data.items.add(new File([new Uint8Array(bytes)],name,{type:mimeType}));
      return data;
    },{bytes:Array.from(audio),name,mimeType});
    await page.locator('.dropzone').dispatchEvent('drop',{dataTransfer:transfer});
  } else {
    await page.locator('input[type="file"]').setInputFiles({name,mimeType,buffer:readFileSync(sample)});
  }
  if (info.project.name==='Chromium desktop') {
    await page.getByLabel('本地预听').click();
    await expect.poll(()=>page.locator('.local-preview audio').evaluate(n=>n.currentTime)).toBeGreaterThan(0);
    await page.getByLabel('暂停预听').click();
  }
  await page.getByRole('button',{name:'开始分析'}).click();
  const timeline=page.getByLabel('波形与和弦时间轴');
  await expect(timeline).toBeVisible({timeout:130000});
  await expect(page.getByLabel('MIDI 钢琴卷帘')).toBeVisible();
  const id=new URL(page.url()).hash.split('/')[1];
  if (info.project.name==='Chromium desktop') {
    const job=await (await page.request.get('/api/v1/analysis/'+id)).json();
    expect(job.options.engine).toBe('multiview');
    const caps=await (await page.request.get('/api/v1/system/capabilities')).json();
    if (caps.chord_engines.includes('multiview')) expect(job.models.chord).toBe('btc-ismir19-btc-cl-int8-multiview-v1');
  }
  const initial=await page.request.get('/api/v1/analysis/'+id+'/chords?source=edited');
  const chords=(await initial.json()).items;
  expect(chords.length).toBeGreaterThan(2);
  await page.getByLabel('跳到和弦').selectOption('0');
  await page.getByLabel('下一个和弦').click();
  await expect(page.getByLabel('跳到和弦')).toHaveValue('1');
  await page.getByLabel('上一个和弦').click();
  await expect(page.getByLabel('跳到和弦')).toHaveValue('0');
  const review=chords.flatMap((c,i)=>c.chord!=='N' && Number.isFinite(c.confidence) && c.confidence<.57?[i]:[]);
  const jump=page.getByRole('button',{name:'待复核 '+review.length,exact:true});
  if (review.length) {
    await jump.click();
    await expect(page.getByLabel('跳到和弦')).toHaveValue(String(review.find(i=>i>0)??0));
  } else await expect(jump).toBeDisabled();
  if (info.project.name==='Chromium desktop') {
    const candidate=page.locator('.alternative button.icon-button:enabled').first();
    const before=await page.getByLabel('编辑和弦').inputValue();
    const pos=await page.getByLabel('播放位置').inputValue();
    await candidate.click();
    await expect.poll(()=>page.evaluate(()=>window.previewStarts.length)).toBeGreaterThan(0);
    await expect(page.getByLabel('编辑和弦')).toHaveValue(before);
    await expect(page.getByLabel('播放位置')).toHaveValue(pos);
  }
  const audio=await page.request.get('/api/v1/analysis/'+id+'/audio',{headers:{Range:'bytes=0-2047'}});
  expect(audio.status()).toBe(206);
  const target=chords.findIndex(c=>c.chord!=='N' && c.start>.1 && c.end-c.start>.6);
  await page.getByLabel('跳到和弦').selectOption(String(target));
  const offset=await page.getByLabel('播放位置').inputValue();
  expect(Math.abs(Number(offset)-chords[target].start)).toBeLessThan(.035);
  await page.getByRole('button',{name:'播放',exact:true}).click();
  await expect.poll(async()=>Number(await page.getByLabel('播放位置').inputValue()),
    {timeout:8000,soft:true,message:'Authenticated native audio must advance the playhead'}).toBeGreaterThan(Number(offset)+.05);
  const pause=page.getByRole('button',{name:'暂停',exact:true});
  if (info.project.name==='Chromium desktop') {
    const motion=await page.evaluate(async () => {
      const slider=document.querySelector('.transport>input');
      const bars=[...document.querySelectorAll('.playhead')];
      const before=[];
      for (let i=0;i<32;i++) {
        await new Promise(requestAnimationFrame);
        before.push({progress:+slider.value, positions:bars.map(bar=>new DOMMatrix(getComputedStyle(bar).transform).m41)});
      }
      return {advances:new Set(before.map(row=>row.progress)).size,
        forward:before.every((row,i)=>i===0||row.progress>=before[i-1].progress),
        aligned:before.every(({positions:[wave,piano]})=>Math.abs(wave-piano)<1)};
    });
    expect(motion.advances).toBeGreaterThan(20);
    expect(motion.forward && motion.aligned).toBe(true);
    const scrubber=page.getByLabel('播放位置');
    const box=await scrubber.boundingBox();
    await page.mouse.move(box.x+box.width*.34,box.y+box.height*.5);
    await page.mouse.down();
    await page.mouse.move(box.x+box.width*.44,box.y+box.height*.5,{steps:8});
    const held=Number(await scrubber.inputValue());
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    expect(Number(await scrubber.inputValue())).toBe(held);
    await page.mouse.up();
    await expect.poll(()=>page.locator('audio').evaluate(node=>node.currentTime)).toBeGreaterThan(held-.2);
    await page.getByLabel('播放速度').selectOption('1.5');
    await expect.poll(()=>page.locator('audio').evaluate(node=>node.playbackRate)).toBe(1.5);
    await page.getByLabel('跳到和弦').selectOption(String(target));
    await page.getByLabel('循环播放').click();
    await expect(page.getByLabel('循环播放')).toHaveAttribute('aria-pressed','true');
    const wrapped=await page.locator('audio').evaluate((node,{start,end}) => new Promise(resolve=>{
      node.currentTime=end-.16;
      const deadline=performance.now()+2600;
      function frame(now) {
        if (!node.seeking && node.currentTime>=start-.025 && node.currentTime<end-.26) resolve(true);
        else if (now>deadline) resolve(false);
        else requestAnimationFrame(frame);
      }
      requestAnimationFrame(frame);
    }),chords[target]);
    expect(wrapped).toBe(true);
    await page.getByLabel('循环播放').click();
  }
  if (await pause.isVisible()) await pause.click();
  await page.getByLabel('跳到和弦').selectOption(String(target));
  await page.getByRole('button',{name:'放大时间轴'}).click();
  const lines = () => page.locator('.playhead').evaluateAll(bars=>bars.map(bar=>bar.hidden?-200:bar.getBoundingClientRect().left));
  await expect.poll(async () => {
    const [wave,piano] = await lines();
    return wave >= 0 && piano >= 0 && Math.abs(wave-piano) <= 1;
  }).toBe(true);
  for (const [symbol,fret,notes,span] of [['F',1,[41,48,53,57,60,65],'6 至 1'],['Bm',2,[47,54,59,62,66],'5 至 1']]) {
    await page.getByLabel('编辑和弦').fill(symbol);
    await page.getByRole('button',{name:'应用编辑'}).click();
    const svg=page.getByRole('img',{name:symbol+' 吉他指法',exact:true});
    await expect(svg.locator('[data-barre]')).toHaveAttribute('data-barre',String(fret));
    await expect(page.locator('.barre-help')).toContainText(span);
    expect(await svg.locator('[data-pitch]').evaluateAll(nodes=>nodes.map(n=>Number(n.dataset.pitch)))).toEqual(notes);
  }
  await page.getByLabel('编辑和弦').fill('Cm7/G');
  await page.getByRole('button',{name:'应用编辑'}).click();
  await expect(page.getByRole('img',{name:'Cm7/G 吉他指法'})).toBeVisible();
  await expect(page.getByRole('img',{name:'Cm7/G 吉他指法'})).toContainText(/B♭|A♯/);
  const guitar=page.getByRole('img',{name:'Cm7/G 吉他指法'});
  const voicing=page.getByLabel('指法方案');
  const firstShape=await guitar.innerHTML();
  await voicing.selectOption({index:1});
  expect(await guitar.innerHTML()).not.toBe(firstShape);
  const pitches=diagram=>diagram.locator('[data-pitch]').evaluateAll(nodes=>nodes.map(node=>Number(node.dataset.pitch)));
  const usesGAsBass=notes=>Math.min(...notes)%12===7 && [0,3,7,10].every(pc=>notes.some(note=>note%12===pc));
  expect(usesGAsBass(await pitches(guitar))).toBe(true);
  const preview=page.getByRole('button',{name:'试听和弦'});
  const nativePosition=await page.locator('audio').evaluate(node=>node.currentTime);
  const listen=async (diagram, first, start=()=>preview.click()) => {
    const notes=await pitches(diagram);
    await page.evaluate(()=>{window.previewStarts=[];});
    await start();
    await expect.poll(()=>page.evaluate(()=>window.previewStarts.length)).toBe(notes.length);
    const playing=await page.evaluate(async () => {
      const analyser=window.previewSignal;
      const samples=new Float32Array(analyser.fftSize);
      const deadline=performance.now()+700;
      do {
        analyser.getFloatTimeDomainData(samples);
        if (samples.some(value=>Math.abs(value)>.01)) return true;
        await new Promise(requestAnimationFrame);
      } while (performance.now()<deadline);
      return false;
    });
    expect(playing).toBe(true);
    const recorded=await page.evaluate(()=>window.previewStarts);
    expect(recorded.every(note=>note.first===first)).toBe(true);
    expect(recorded.map(note=>Math.round(note.pitch)).sort((a,b)=>a-b)).toEqual(notes.sort((a,b)=>a-b));
    return recorded.map(note=>note.at-recorded[0].at);
  };
  const strum=await listen(guitar,40);
  expect(strum[1]).toBeCloseTo(.024,5);
  expect(strum.at(-1)).toBeGreaterThan(strum[1]);
  await page.getByLabel('指法乐器').selectOption('piano');
  const piano=page.getByRole('img',{name:'Cm7/G 钢琴指法'});
  await expect(piano).toBeVisible();
  await expect(piano).toContainText('L5');
  const close=await pitches(piano);
  await voicing.selectOption('spread');
  const spread=await pitches(piano);
  expect(usesGAsBass(spread)).toBe(true);
  expect(spread).not.toEqual(close);
  await voicing.selectOption('high');
  expect(usesGAsBass(await pitches(piano))).toBe(true);
  expect(await listen(piano,48)).toEqual(Array((await pitches(piano)).length).fill(0));
  expect(await page.locator('audio').evaluate(node=>({position:node.currentTime,paused:node.paused})))
    .toEqual({position:nativePosition,paused:true});
  const timelineSwitch=page.getByRole('button',{name:'色块试听'});
  await expect(timelineSwitch).toHaveAttribute('aria-pressed','false');
  await page.getByRole('button',{name:'缩小时间轴'}).click();
  const end=Number(await page.locator('.transport>input').getAttribute('max'));
  const timelineX=async time=>timeline.evaluate((canvas, fraction)=>46+(canvas.clientWidth-46)*fraction,time/end);
  const x=await timelineX((chords[target].start+chords[target].end)/2);
  const hit=(y)=>info.project.use.hasTouch?timeline.tap({position:{x,y}}):timeline.click({position:{x,y}});
  const starts=()=>page.evaluate(()=>window.previewStarts.length);
  const movedToChord=()=>expect.poll(async()=>Math.abs(Number(await page.getByLabel('播放位置').inputValue())-chords[target].start)).toBeLessThan(.035);
  await page.evaluate(()=>{window.previewStarts=[];});
  await hit(105);
  await hit(45);
  await movedToChord();
  expect(await starts()).toBe(0);

  await timelineSwitch.click();
  await expect(timelineSwitch).toHaveAttribute('aria-pressed','true');
  await hit(105);
  expect(await starts()).toBe(0);
  const position=page.getByLabel('播放位置');
  const parked=await position.inputValue();
  expect(Math.abs(+parked-chords[target].start)).toBeGreaterThan(.15);
  const keys=await listen(piano,48,()=>hit(45));
  expect(keys).toEqual(Array(keys.length).fill(0));
  expect(await position.inputValue()).toBe(parked);
  await page.getByLabel('指法乐器').selectOption('guitar');
  await expect(voicing).toHaveValue('1');
  const strings=await listen(guitar,40,()=>hit(45));
  expect(strings[1]).toBeCloseTo(.024,5);
  expect(await position.inputValue()).toBe(parked);
  await expect(page.getByRole('button',{name:'播放',exact:true})).toBeVisible();

  if (info.project.name==='Chromium desktop') {
    await timeline.dblclick({position:{x,y:45}});
    await expect(page.getByLabel('循环播放')).toHaveAttribute('aria-pressed','false');
    expect(await position.inputValue()).toBe(parked);
    await page.getByLabel('跳到和弦').selectOption('0');
    await page.getByRole('button',{name:'播放',exact:true}).click();
    await expect.poll(async()=>Number(await position.inputValue())).toBeGreaterThan(.1);
    const media=page.locator('audio');
    const before=await media.evaluate(node=>{
      window.seekCount=0;
      node.addEventListener('seeking',()=>window.seekCount++);
      return node.currentTime;
    });
    await page.evaluate(()=>{window.previewStarts=[];});
    await hit(45);
    await expect.poll(starts).toBeGreaterThan(1);
    await expect.poll(()=>media.evaluate(node=>node.currentTime)).toBeGreaterThan(before+.12);
    expect(await page.evaluate(()=>window.seekCount)).toBe(0);
    await pause.click();
    await timelineSwitch.click();
    await timeline.dblclick({position:{x,y:45}});
    await movedToChord();
    await expect(page.getByLabel('循环播放')).toHaveAttribute('aria-pressed','true');
    await page.getByLabel('循环播放').click();
    await timelineSwitch.click();
    await timeline.scrollIntoViewIfNeeded();
    const box=await timeline.boundingBox();
    const edge=await timelineX(chords[target].end);
    const endField=page.locator('.chord-form input[name=end]');
    const beforeDrag=await endField.inputValue();
    await page.evaluate(()=>{window.previewStarts=[];});
    await page.mouse.move(box.x+edge-3,box.y+46);
    await page.mouse.down();
    await page.mouse.move(box.x+edge-16,box.y+46,{steps:4});
    await page.mouse.up();
    await expect(endField).not.toHaveValue(beforeDrag);
    expect(await starts()).toBe(0);
    await page.locator('.inspector').getByTitle('撤销').click();
    await expect(endField).toHaveValue(beforeDrag);
  }
  await page.locator('.inspector').getByRole('button',{name:'保存',exact:true}).click();
  await expect.poll(async()=>{
    const resp=await page.request.get('/api/v1/analysis/'+id+'/chords');
    return (await resp.json()).items[target].chord;
  }).toBe('Cm7/G');
  await page.getByRole('button',{name:'新增音符'}).click();
  await page.getByLabel('力度',{exact:true}).fill('73');
  await page.locator('.note-form').getByRole('button',{name:'应用',exact:true}).click();
  await page.locator('.piano-foot').getByRole('button',{name:'保存',exact:true}).click();
  await expect.poll(async()=>{
    const resp=await page.request.get('/api/v1/analysis/'+id+'/notes');
    return (await resp.json()).version;
  }).toBe(1);
  await page.getByRole('button',{name:'导出',exact:true}).click();
  await page.getByLabel('格式').selectOption('mid');
  const transfer=page.waitForEvent('download');
  await page.getByRole('button',{name:'下载文件'}).click();
  expect((await transfer).suggestedFilename()).toMatch(/\.mid$/);
  await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+2)).toBe(true);
  await page.screenshot({path:info.outputPath('studio.png'),fullPage:true});
  await page.reload();
  await expect(timelineSwitch).toHaveAttribute('aria-pressed','true');
  await timelineSwitch.click();
  await expect(timelineSwitch).toHaveAttribute('aria-pressed','false');
  const viewer=await browser.newPage({viewport:page.viewportSize()});
  try {
    const publicPath='/api/v1/public/analyses/'+id;
    const url=new URL('/',page.url());
    const privateRequests=[];
    viewer.on('request',request=>{
      if (new URL(request.url()).pathname.startsWith('/api/v1/analysis/'+id)) privateRequests.push(request.url());
    });
    await viewer.goto(url.href);
    const recent=viewer.getByRole('region',{name:'公开最近识别'});
    const result=recent.locator('a[href="#public/'+id+'"]');
    await expect(result).toBeVisible();
    if (info.project.name==='Chromium desktop') {
      await viewer.getByLabel('搜索公开曲目').fill('%_absent');
      await expect(recent.getByText('未找到匹配的曲目')).toBeVisible();
      await viewer.getByLabel('搜索公开曲目').fill(path.parse(name).name);
      await expect(result).toBeVisible();
    }
    await expect(result.locator('..')).toHaveClass('history-row');
    await result.click();
    await expect(viewer.getByRole('heading',{name:path.parse(name).name,exact:true})).toBeVisible();
    const publicTimeline=viewer.getByLabel('节拍与和弦时间轴');
    await expect(publicTimeline).toBeVisible();
    await expect(viewer.getByLabel('MIDI 钢琴卷帘')).toBeVisible();
    await expect(viewer.getByRole('heading',{name:'和弦详情'})).toBeVisible();
    await expect(viewer.getByLabel('试听来源')).toHaveValue('midi');
    await expect(viewer.locator('option[value="audio"]')).toHaveJSProperty('disabled',true);
    await expect(viewer.getByRole('button',{name:'导出',exact:true})).toHaveCount(0);
    await expect(viewer.getByLabel('编辑和弦')).toHaveCount(0);
    await expect(viewer.getByRole('button',{name:'新增音符'})).toHaveCount(0);
    const report=await (await viewer.request.get(new URL(publicPath,url).href)).json();
    const region=report.chords[target];
    const center=await publicTimeline.evaluate((node,fraction)=>46+(node.clientWidth-46)*fraction,
      (region.start+region.end)/2/report.duration);
    await publicTimeline.click({position:{x:center,y:46}});
    await expect(viewer.getByLabel('跳到和弦')).toHaveValue(String(target));
    const position=viewer.getByLabel('播放位置');
    expect(Math.abs(Number(await position.inputValue())-region.start)).toBeLessThan(.035);
    await viewer.getByRole('button',{name:'播放',exact:true}).click();
    await expect.poll(async()=>Number(await position.inputValue())).toBeGreaterThan(region.start+.05);
    await viewer.getByRole('button',{name:'暂停',exact:true}).click();
    expect(privateRequests).toEqual([]);
    await expect.poll(()=>viewer.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+2)).toBe(true);
    await viewer.screenshot({path:info.outputPath('public-studio.png'),fullPage:true});
    await viewer.getByRole('button',{name:'切换到英文'}).click();
    await expect(viewer.getByLabel('Beat and chord timeline')).toBeVisible();
    await expect(viewer.getByText('By Inmylir',{exact:true})).toBeVisible();
    const optimized=await (await page.request.get('/api/v1/analysis/'+id+'/chords?source=optimized')).json();
    expect(report.chords).toEqual(optimized.items);
    expect(await viewer.locator('audio').count()).toBe(0);
    expect((await viewer.request.get(new URL('/api/v1/analysis/'+id+'/audio',url).href)).status()).toBe(401);
    await page.getByRole('button',{name:'从最近识别移除'}).click();
    await expect(page.getByRole('button',{name:'公开识别结果'})).toBeVisible();
    expect((await viewer.request.get(new URL(publicPath,url).href)).status()).toBe(404);
  } finally {await viewer.close();}
  await page.goto('/#home');
  await page.getByLabel('搜索我的文件').fill('missing_100%');
  await expect(page.getByText('未找到匹配的文件')).toBeVisible();
  await page.getByLabel('搜索我的文件').fill(name);
  await expect(page.getByText(name,{exact:true})).toBeVisible();
  expect(errors).toEqual([]);
});
