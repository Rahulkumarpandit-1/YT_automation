import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { bibleCast } from './bible_sizes.mjs';
import { renderChar } from './castkit.mjs';
import { MEMES } from './memes.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const pwPath = path.resolve(__dirname, '..', '..', 'threejs_film', 'node_modules', 'playwright');
const { chromium } = require(pwPath);

const cfgPath = process.argv[2];
const outDir = process.argv[3];
if (!cfgPath || !outDir) {
  console.error('Usage: node render_actor_clip.mjs <actor.json> <out_frames_dir>');
  process.exit(1);
}

const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf-8'));
fs.mkdirSync(outDir, { recursive: true });

async function findActor(name) {
  const target = String(name || 'programmer').toLowerCase();
  let first = null;
  for (let i = 1; i <= 15; i++) {
    const cast = await bibleCast(i);
    if (!first && cast.length) first = cast[0];
    const hit = cast.find((c) => String(c.name || '').toLowerCase() === target);
    if (hit) return hit;
  }
  return first || { name: 'host', form: 'standard', size: 'standard', coat: '#2563eb' };
}

const baseSpec = await findActor(cfg.actorName);
const faceKey = (cfg.face && MEMES[cfg.face]) ? cfg.face : 'jawdrop';
const spec = {
  ...baseSpec,
  face: faceKey,
  view: cfg.view || '3/4',
};

const W = Number(cfg.width || 1080);
const H = Number(cfg.height || 1920);
const fps = Number(cfg.fps || 30);
const dur = Math.max(0.5, Number(cfg.duration || 2.5));
const totalFrames = Math.max(8, Math.round(dur * fps));
const cx = 300;
const rendered = renderChar(spec, cx);
const charScale = Number(cfg.scale || 0.78);
const anchorX = Number(cfg.anchorX ?? (W * 0.27));
const anchorY = Number(cfg.anchorY ?? (H * 0.79));
const flipX = cfg.flip ? -1 : 1;
const action = String(cfg.action || 'talk_pulse');

const html = `<!DOCTYPE html><html><body style="margin:0;background:transparent;overflow:hidden;width:${W}px;height:${H}px;">
<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">
  <defs>${rendered.defs}
    <radialGradient id="floorSh"><stop offset="0" stop-color="rgba(0,0,0,0.52)"/><stop offset="1" stop-color="rgba(0,0,0,0)"/></radialGradient>
  </defs>
  <ellipse id="sh" cx="${anchorX}" cy="${anchorY + 6}" rx="${170 * charScale}" ry="${26 * charScale}" fill="url(#floorSh)"/>
  <g id="actor_root" transform="translate(${anchorX},${anchorY}) scale(${flipX * charScale},${charScale}) translate(${-cx},-1010)">
    ${rendered.body}
  </g>
</svg>
<script>
window.__setFrame = (u) => {
  const el = document.getElementById('actor_root');
  const sh = document.getElementById('sh');
  let dy = 0, rot = 0, sx = ${flipX * charScale}, sy = ${charScale};
  if (${JSON.stringify(action)} === 'shock_recoil') {
    const k = Math.sin(Math.min(1, u * 1.4) * Math.PI);
    dy = -26 * k; rot = -6 * k; sx *= (1 + 0.04 * k); sy *= (1 - 0.04 * k);
  } else if (${JSON.stringify(action)} === 'panic_shake') {
    dy = -Math.abs(Math.sin(u * Math.PI * 6)) * 22;
    rot = Math.sin(u * Math.PI * 10) * 4.5;
  } else if (${JSON.stringify(action)} === 'walk_bob') {
    dy = -Math.abs(Math.sin(u * Math.PI * 5)) * 20;
    rot = Math.sin(u * Math.PI * 5) * 3.0;
  } else {
    const b = Math.sin(u * Math.PI * 4.5);
    dy = -Math.abs(b) * 12;
    sy = ${charScale} * (1 + 0.03 * b);
  }
  el.setAttribute('transform', \`translate(${anchorX},${anchorY} + dy) scale(\${sx},\${sy}) rotate(\${rot},${cx},800) translate(${-cx},-1010)\`.replace('${anchorX},${anchorY} + dy', \`${anchorX},\${${anchorY} + dy}\`));
  sh.setAttribute('rx', String(${170 * charScale} * (1 - Math.min(0.25, Math.abs(dy) / 140))));
};
</script>
</body></html>`;

const browser = await chromium.launch({ headless: true });
try {
  const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 1 });
  await page.setContent(html, { waitUntil: 'load' });
  for (let i = 0; i < totalFrames; i++) {
    const u = totalFrames > 1 ? i / (totalFrames - 1) : 0;
    await page.evaluate((uv) => window.__setFrame(uv), u);
    const fpath = path.join(outDir, `f_${String(i).padStart(5, '0')}.png`);
    await page.screenshot({ path: fpath, type: 'png', omitBackground: true });
  }
  console.log(JSON.stringify({ ok: true, frames: totalFrames, actor: spec.name, face: faceKey }));
} finally {
  await browser.close();
}
