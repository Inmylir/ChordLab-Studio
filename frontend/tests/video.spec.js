import {expect, test} from '@playwright/test';
import {readFileSync} from 'node:fs';

test('imports a real public video and shares its completed analysis', async ({page, browser}) => {
  const video = process.env.CHORDLAB_E2E_VIDEO;
  test.skip(!video, 'Set CHORDLAB_E2E_VIDEO to a licensed video on an enabled provider.');
  const password = process.env.CHORDLAB_E2E_PASSWORD || readFileSync('../.local/browser-test-pass', 'utf8').trim();

  await page.goto('/#settings');
  await page.getByText('使用已有账号', {exact:true}).click();
  await page.getByLabel('用户名').fill(process.env.CHORDLAB_E2E_USER || 'test-studio');
  await page.getByLabel('密码').fill(password);
  await page.getByRole('button', {name:'登录', exact:true}).click();
  await page.getByRole('link', {name:'工作台', exact:true}).click();
  await expect(page.getByRole('heading', {name:'从视频链接分析'})).toBeVisible();
  await page.getByLabel('公开视频链接').fill('分享视频 ' + video);
  await page.getByRole('button', {name:'提取音频并分析'}).click();
  await expect(page).toHaveURL(/#import\/[a-f0-9]{32}/);
  await expect(page.getByLabel('波形与和弦时间轴')).toBeVisible({timeout:125000});

  const analysisPath = '/api/v1/analysis/' + new URL(page.url()).hash.split('/')[1];
  const report = await (await page.request.get(analysisPath)).json();
  expect(report.video_source.url.startsWith('https://')).toBeTruthy();
  expect(report.duration).toBeGreaterThan(0);
  const audio = await page.request.get(analysisPath + '/audio', {headers:{Range:'bytes=0-1023'}});
  expect(audio.status()).toBe(206);

  const guest = await browser.newPage();
  try {
    await guest.goto(new URL('/', page.url()).href);
    await expect(guest.getByRole('heading', {name:'公开最近识别'})).toBeVisible();
    const recent = guest.getByRole('region', {name:'公开最近识别'});
    const record=recent.locator('li').filter({has:guest.locator('a[href="#public/'+report.id+'"]')});
    await expect(record.getByRole('link', {name:'打开视频来源'})).toHaveAttribute('href', report.video_source.url);
    await record.getByRole('link',{name:/查看识别结果/}).click();
    await expect(guest.getByRole('heading',{name:'和弦进行'})).toBeVisible();
    expect((await guest.request.get(new URL(analysisPath + '/audio', page.url()).href)).status()).toBe(401);
    await page.getByRole('button', {name:'从最近识别移除'}).click();
    await expect(page.getByRole('button', {name:'公开识别结果'})).toBeVisible();
  } finally {
    await guest.close();
  }
});
