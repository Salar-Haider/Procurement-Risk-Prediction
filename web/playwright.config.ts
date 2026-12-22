import {defineConfig} from '@playwright/test'
export default defineConfig({testDir:'./tests',workers:1,fullyParallel:false,timeout:120000,expect:{timeout:10000},use:{baseURL:process.env.PRP_TEST_URL||'http://127.0.0.1:8765',headless:true,actionTimeout:12000,launchOptions:process.env.PRP_CHROMIUM_PATH?{executablePath:process.env.PRP_CHROMIUM_PATH}:undefined},reporter:'line'})
