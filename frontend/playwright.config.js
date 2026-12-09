import {defineConfig, devices} from '@playwright/test';

export default defineConfig({
  testDir:'./tests', timeout:160000, workers:1, reporter:'list',
  use:{baseURL:process.env.CHORDLAB_E2E_BASE || 'http://127.0.0.1:5173',trace:'retain-on-failure'},
  projects:[
    {name:'Chromium desktop',use:{...devices['Desktop Chrome']}},
    {name:'Firefox desktop',use:{...devices['Desktop Firefox']}},
    {name:'WebKit tablet',use:{...devices['iPad landscape'],browserName:'webkit'}},
    {name:'Mobile Chromium',use:{...devices['Pixel 7']}},
  ],
});
