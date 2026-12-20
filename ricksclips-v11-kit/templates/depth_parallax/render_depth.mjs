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
  console.error('Usage: node render_depth.mjs <shot.json> <frames_dir>');
  process.exit(1);
}

const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf-8'));
fs.mkdirSync(outFramesDir, { recursive: true });

const toDataUrl = (filePath) => {
  const ext = path.extname(filePath).toLowerCase().replace('.', '') || 'png';
  const b64 = fs.readFileSync(filePath).toString('base64');
  return `data:image/${ext === 'jpg' ? 'jpeg' : ext};base64,${b64}`;
};

const width = cfg.renderWidth || cfg.width || 720;
const height = cfg.renderHeight || cfg.height || 1280;
const fps = cfg.fps || 30;
const duration = Math.max(0.5, Number(cfg.duration || 3.0));
const totalFrames = Math.max(1, Math.round(duration * fps));

const browser = await chromium.launch({
  headless: true,
  args: [
    '--use-gl=angle',
    '--use-angle=swiftshader',
    '--enable-webgl',
    '--ignore-gpu-blocklist',
  ],
});

try {
  const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 1 });
  const htmlUrl = 'file:///' + path.resolve(__dirname, 'depth_shot.html').replace(/\\/g, '/');
  await page.goto(htmlUrl, { waitUntil: 'load' });
  await page.evaluate(
    async (c) => {
      await window.__initDepthShot(c);
    },
    {
      ...cfg,
      width,
      height,
      plateUrl: toDataUrl(cfg.plate),
      depthUrl: toDataUrl(cfg.depth),
    }
  );

  for (let i = 0; i < totalFrames; i++) {
    const u = totalFrames > 1 ? i / (totalFrames - 1) : 0;
    const tSec = i / fps;
    await page.evaluate(({ u, tSec }) => window.__renderFrame(u, tSec), { u, tSec });
    const outFile = path.join(outFramesDir, `f_${String(i).padStart(5, '0')}.jpg`);
    await page.screenshot({ path: outFile, type: 'jpeg', quality: 92 });
  }
  console.log(JSON.stringify({ ok: true, frames: totalFrames, fps, width, height }));
} finally {
  await browser.close();
}
