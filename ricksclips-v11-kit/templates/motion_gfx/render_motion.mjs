import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const pwPath = path.resolve(__dirname, '..', 'threejs_film', 'node_modules', 'playwright');
const { chromium } = require(pwPath);

const args = process.argv.slice(2);
const cfgPath = args[0];
const outFramesDir = args[1];
if (!cfgPath || !outFramesDir) {
  console.error('Usage: node render_motion.mjs <shot.json> <frames_dir>');
  process.exit(1);
}

const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf-8'));
fs.mkdirSync(outFramesDir, { recursive: true });

const width = cfg.renderWidth || cfg.width || 720;
const height = cfg.renderHeight || cfg.height || 1280;
const fps = cfg.fps || 30;
const duration = Math.max(0.5, Number(cfg.duration || 3.0));
const totalFrames = Math.max(1, Math.round(duration * fps));
const transparent = Boolean(cfg.transparent);

const browser = await chromium.launch({ headless: true });

try {
  const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 1 });
  const htmlUrl = 'file:///' + path.resolve(__dirname, 'motion_stage.html').replace(/\\/g, '/');
  await page.goto(htmlUrl, { waitUntil: 'load' });
  await page.evaluate((c) => window.__initMotionStage(c), {
    ...cfg,
    width,
    height,
  });

  for (let i = 0; i < totalFrames; i++) {
    const u = totalFrames > 1 ? i / (totalFrames - 1) : 0;
    const tSec = i / fps;
    await page.evaluate(({ u, tSec }) => window.__renderMotionFrame(u, tSec), { u, tSec });
    const ext = transparent ? 'png' : 'jpg';
    const outFile = path.join(outFramesDir, `f_${String(i).padStart(5, '0')}.${ext}`);
    await page.screenshot({
      path: outFile,
      type: transparent ? 'png' : 'jpeg',
      ...(transparent ? { omitBackground: true } : { quality: 92 }),
    });
  }
  console.log(JSON.stringify({ ok: true, frames: totalFrames, fps, width, height, transparent }));
} finally {
  await browser.close();
}
