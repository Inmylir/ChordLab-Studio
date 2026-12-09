import {test, expect} from '@playwright/test';
import {readFileSync} from 'node:fs';
import path from 'node:path';

test('records and edits chord and MIDI analysis from real audio', async ({page},info) => {
  const sample=process.env.CHORDLAB_E2E_AUDIO;
  const password=process.env.CHORDLAB_E2E_PASSWORD || readFileSync('../.local/browser-test-pass','utf8').trim();
  const errors=[];
  page.on('pageerror',err=>errors.push(err.message));
  await page.goto('/');
  await page.getByLabel('用户名').fill(process.env.CHORDLAB_E2E_USER || 'test-studio');
  await page.getByLabel('密码').fill(password);
  await page.getByRole('button',{name:'登录',exact:true}).click();
  await expect(page.getByRole('heading',{name:'分析一首音乐'})).toBeVisible();
  await page.screenshot({path:info.outputPath('home.png')});
  const name=info.project.name.replaceAll(' ','-')+'-'+path.basename(sample);
  if (info.project.name==='Chromium desktop') {
    const audio=readFileSync(sample);
    const transfer=await page.evaluateHandle(({bytes,name}) => {
      const data=new DataTransfer();
      data.items.add(new File([new Uint8Array(bytes)],name,{type:'audio/wav'}));
      return data;
    },{bytes:Array.from(audio),name});
    await page.locator('.dropzone').dispatchEvent('drop',{dataTransfer:transfer});
  } else {
    await page.locator('input[type="file"]').setInputFiles({name,mimeType:'audio/wav',buffer:readFileSync(sample)});
  }
  await page.getByRole('button',{name:'开始分析'}).click();
  const timeline=page.getByLabel('波形与和弦时间轴');
  await expect(timeline).toBeVisible({timeout:130000});
  await expect(page.getByLabel('MIDI 钢琴卷帘')).toBeVisible();
  const id=new URL(page.url()).hash.split('/')[1];
  const raw=await page.request.get('/api/v1/analysis/'+id+'/chords?source=raw');
  const chords=(await raw.json()).items;
  expect(chords.length).toBeGreaterThan(2);
  const audio=await page.request.get('/api/v1/analysis/'+id+'/audio',{headers:{Range:'bytes=0-2047'}});
  expect(audio.status()).toBe(206);
  const target=chords.findIndex(c=>c.chord!=='N' && c.start>.1);
  await page.getByLabel('跳到和弦').selectOption(String(target));
  const offset=await page.getByLabel('播放位置').inputValue();
  expect(Math.abs(Number(offset)-chords[target].start)).toBeLessThan(.035);
  await page.getByRole('button',{name:'播放',exact:true}).click();
  await expect.poll(async()=>Number(await page.getByLabel('播放位置').inputValue()),
    {timeout:8000,soft:true,message:'Authenticated native audio must advance the playhead'}).toBeGreaterThan(Number(offset)+.05);
  const pause=page.getByRole('button',{name:'暂停',exact:true});
  if (await pause.isVisible()) await pause.click();
  await page.getByRole('button',{name:'放大时间轴'}).click();
  const lines = () => page.evaluate(() => {
    return ['.timeline-canvas','.piano-canvas'].map((selector,index) => {
      const canvas = document.querySelector(selector);
      const ratio = canvas.width / canvas.clientWidth;
      const row = canvas.getContext('2d').getImageData(0,Math.round((index ? 4 : 73) * ratio),canvas.width,1).data;
      for (let x = 0; x < canvas.width; x++) {
        const i = x * 4;
        if (row[i] === 240 && row[i+1] === 234 && row[i+2] === 255) return x / ratio;
      }
      return -200;
    });
  });
  await expect.poll(async () => {
    const [wave,piano] = await lines();
    return wave >= 0 && piano >= 0 && Math.abs(wave-piano) <= 1;
  }).toBe(true);
  await page.getByLabel('编辑和弦').fill('Cm7');
  await page.getByRole('button',{name:'应用编辑'}).click();
  await page.locator('.inspector').getByRole('button',{name:'保存',exact:true}).click();
  await expect.poll(async()=>{
    const resp=await page.request.get('/api/v1/analysis/'+id+'/chords');
    return (await resp.json()).items[target].chord;
  }).toBe('Cm7');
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
  expect(errors).toEqual([]);
});
