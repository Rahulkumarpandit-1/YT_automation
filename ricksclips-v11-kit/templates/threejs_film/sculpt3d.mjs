// SCULPT3D (kit hero prop + physical FX adapter over templates/pieces/fx/*)
// Provides curved beveled ExtrudeGeometry / LatheGeometry / TubeGeometry prop builders + frame-accurate
// quiver / highlight / impact recoil synced to templates/pieces/fxmath without duplicating any kit FX logic.
import { lightBand, markGlow, strongBlink } from '/pieces/fx/highlight_part.js';
import { timetable, thingAt, boardShake, countIn } from '/pieces/fx/fly_and_hit.js';

export const partFx = { lightBand, markGlow, strongBlink, timetable, thingAt, boardShake, countIn, sparkBurst: () => 0, pulseGlow: () => 1 };

export function makeSculpt3d(THREE, scene, ctx) {
  const { B2T, toon, pbr, relief } = ctx;

  function roundedRectShape(w, h, r) {
    const hw = w * 0.5, hh = h * 0.5;
    const rad = Math.min(r, hw * 0.45, hh * 0.45);
    const s = new THREE.Shape();
    s.moveTo(-hw + rad, -hh);
    s.lineTo(hw - rad, -hh);
    s.quadraticCurveTo(hw, -hh, hw, -hh + rad);
    s.lineTo(hw, hh - rad);
    s.quadraticCurveTo(hw, hh, hw - rad, hh);
    s.lineTo(-hw + rad, hh);
    s.quadraticCurveTo(-hw, hh, -hw, hh - rad);
    s.lineTo(-hw, -hh + rad);
    s.quadraticCurveTo(-hw, -hh, -hw + rad, -hh);
    return s;
  }

  function extrudeBox(w, h, d, r = 0.04, mat = null, bevel = 0.022) {
    const innerH = Math.max(0.04, h - bevel * 2);
    const innerW = Math.max(0.04, w - bevel * 2);
    const innerD = Math.max(0.04, d - bevel * 2);
    const geo = new THREE.ExtrudeGeometry(roundedRectShape(innerW, innerD, r), {
      depth: innerH,
      bevelEnabled: true,
      bevelThickness: bevel,
      bevelSize: bevel,
      bevelSegments: 3,
      curveSegments: 8,
    });
    geo.rotateX(-Math.PI / 2);
    geo.computeBoundingBox();
    const minY = geo.boundingBox.min.y;
    geo.translate(0, -minY, 0);
    const mesh = new THREE.Mesh(geo, mat || toon('#c9a87c'));
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    mesh.group = mesh;
    return mesh;
  }

  function makeWheel(radius = 0.34, width = 0.22, { withChalk = false, valveAngle = 0.55 } = {}) {
    const wg = new THREE.Group();
    const rubber = relief ? relief('stone', '#1d2128', { scale: 2.2 }) : toon('#1d2128');
    const tireGeo = new THREE.CylinderGeometry(radius, radius, width, 28);
    tireGeo.rotateX(Math.PI / 2);
    const tire = new THREE.Mesh(tireGeo, rubber);
    tire.castShadow = true;
    wg.add(tire);

    // Sidewall beveled lip ring
    const lipGeo = new THREE.TorusGeometry(radius * 0.72, radius * 0.09, 10, 24);
    const lipF = new THREE.Mesh(lipGeo, toon('#2b303a'));
    lipF.position.z = width * 0.45;
    wg.add(lipF);

    // Alloy rim dish + 5 sculpted spokes + chrome center cap
    const steel = pbr && pbr.metal ? pbr.metal('steel') : toon('#cfd6e0');
    const rimGeo = new THREE.CylinderGeometry(radius * 0.58, radius * 0.58, width + 0.015, 22);
    rimGeo.rotateX(Math.PI / 2);
    const rim = new THREE.Mesh(rimGeo, steel);
    wg.add(rim);

    const hub = new THREE.Mesh(new THREE.CylinderGeometry(radius * 0.17, radius * 0.19, width + 0.035, 16), toon('#3a4250'));
    hub.rotation.x = Math.PI / 2;
    wg.add(hub);

    for (let i = 0; i < 5; i++) {
      const a = (i * Math.PI * 2) / 5;
      const spoke = new THREE.Mesh(new THREE.BoxGeometry(radius * 0.11, radius * 0.44, width + 0.025), steel);
      spoke.position.set(Math.cos(a) * radius * 0.28, Math.sin(a) * radius * 0.28, 0);
      spoke.rotation.z = a - Math.PI / 2;
      wg.add(spoke);
    }

    // Crisp red/brass valve stem marker at exact clock angle
    const brass = pbr && pbr.metal ? pbr.metal('brass') : toon('#f2b138');
    const valveHolder = new THREE.Group();
    const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.016, 0.016, 0.055, 10), brass);
    const cap = new THREE.Mesh(new THREE.SphereGeometry(0.024, 12, 10), new THREE.MeshBasicMaterial({ color: '#ff2b2b', toneMapped: false }));
    cap.position.y = 0.032;
    valveHolder.add(stem, cap);
    valveHolder.position.set(Math.cos(valveAngle) * radius * 0.50, Math.sin(valveAngle) * radius * 0.50, width * 0.54);
    valveHolder.rotation.z = valveAngle - Math.PI / 2;
    wg.add(valveHolder);

    // Animated white chalk stroke arc across outer tire tread
    let chalkMesh = null;
    if (withChalk) {
      const cv = document.createElement('canvas');
      cv.width = 256; cv.height = 128;
      const g2 = cv.getContext('2d');
      const tex = new THREE.CanvasTexture(cv);
      tex.colorSpace = THREE.SRGBColorSpace;
      const drawChalk = (progress) => {
        const p = Math.max(0, Math.min(1, progress));
        g2.clearRect(0, 0, 256, 128);
        if (p > 0.02) {
          g2.strokeStyle = 'rgba(248, 250, 252, 0.96)';
          g2.lineWidth = 26;
          g2.lineCap = 'round';
          g2.beginPath();
          g2.moveTo(28, 34);
          g2.quadraticCurveTo(128, 18, 28 + 200 * p, 92 * p + 34 * (1 - p));
          g2.stroke();
        }
        tex.needsUpdate = true;
      };
      drawChalk(1.0);
      chalkMesh = new THREE.Mesh(
        new THREE.CylinderGeometry(radius + 0.008, radius + 0.008, width * 0.72, 24, 1, true, -0.45, 0.9),
        new THREE.MeshBasicMaterial({ map: tex, transparent: true, side: THREE.DoubleSide, depthWrite: false, toneMapped: false })
      );
      chalkMesh.rotation.x = Math.PI / 2;
      chalkMesh.rotation.y = Math.PI * 0.25;
      chalkMesh.userData.drawChalk = drawChalk;
      wg.add(chalkMesh);
    }

    return {
      group: wg,
      valveHolder,
      chalkMesh,
      tire,
      get rotation() { return wg.rotation; },
      get position() { return wg.position; },
      get scale() { return wg.scale; },
      get visible() { return wg.visible; },
      set visible(v) { wg.visible = Boolean(v); },
      get name() { return wg.name; },
      set name(v) { wg.name = v; },
    };
  }

  function sedan(opts = {}) {
    const col = opts.color || '#3b78b8';
    const glassCol = opts.glass || '#21354a';
    const rimRadius = opts.wheelRadius || 0.34;
    const widthX = opts.length || 3.6;
    const depthZ = opts.width || 1.56;
    const car = new THREE.Group();
    const paintMat = toon(col);
    const trimMat = pbr && pbr.metal ? pbr.metal('steel') : toon('#cfd6e0');
    const darkTrim = toon('#242933');
    const glassMat = new THREE.MeshToonMaterial({ color: glassCol, transparent: true, opacity: 0.88 });

    // Sculpted side profile silhouette along X (ExtrudeGeometry along Z depth)
    const hw = widthX * 0.5;
    const prof = new THREE.Shape();
    prof.moveTo(-hw + 0.10, 0.24);
    prof.quadraticCurveTo(-hw - 0.02, 0.45, -hw + 0.06, 0.64);     // front nose
    prof.lineTo(-hw * 0.44, 0.74);                                   // hood crest
    prof.quadraticCurveTo(-hw * 0.26, 1.24, -hw * 0.14, 1.32);       // A-pillar rake
    prof.lineTo(hw * 0.26, 1.32);                                    // curved roof peak
    prof.quadraticCurveTo(hw * 0.44, 1.25, hw * 0.58, 0.82);         // C-pillar slope
    prof.lineTo(hw - 0.08, 0.76);                                    // trunk deck
    prof.quadraticCurveTo(hw + 0.03, 0.52, hw - 0.06, 0.24);         // rear fascia
    prof.lineTo(hw * 0.62 + 0.34, 0.24);
    prof.absarc(hw * 0.62, 0.24, 0.37, 0, Math.PI, false);           // rear wheel arch cutout
    prof.lineTo(-hw * 0.60 + 0.37, 0.24);
    prof.absarc(-hw * 0.60, 0.24, 0.37, 0, Math.PI, false);          // front wheel arch cutout
    prof.closePath();

    const bodyGeo = new THREE.ExtrudeGeometry(prof, {
      depth: depthZ - 0.14,
      bevelEnabled: true,
      bevelThickness: 0.075,
      bevelSize: 0.055,
      bevelSegments: 4,
      curveSegments: 16,
    });
    bodyGeo.translate(0, 0, -(depthZ - 0.14) * 0.5);
    const bodyMesh = new THREE.Mesh(bodyGeo, paintMat);
    bodyMesh.castShadow = true;
    bodyMesh.receiveShadow = true;
    car.add(bodyMesh);

    // Side recessed window panels (front & rear cabin glass)
    const winShape = new THREE.Shape();
    winShape.moveTo(-hw * 0.34, 0.80);
    winShape.quadraticCurveTo(-hw * 0.22, 1.18, -hw * 0.12, 1.24);
    winShape.lineTo(hw * 0.24, 1.24);
    winShape.quadraticCurveTo(hw * 0.38, 1.18, hw * 0.48, 0.82);
    winShape.closePath();
    const winGeo = new THREE.ExtrudeGeometry(winShape, { depth: depthZ + 0.015, bevelEnabled: false, curveSegments: 12 });
    winGeo.translate(0, 0, -(depthZ + 0.015) * 0.5);
    const sideGlass = new THREE.Mesh(winGeo, glassMat);
    car.add(sideGlass);

    // Chrome front & rear rounded bumpers + door beltline molding
    const fBumper = extrudeBox(0.16, 0.16, depthZ + 0.06, 0.04, trimMat, 0.02);
    fBumper.position.set(-hw - 0.03, 0.22, 0);
    const rBumper = extrudeBox(0.16, 0.16, depthZ + 0.06, 0.04, trimMat, 0.02);
    rBumper.position.set(hw + 0.03, 0.22, 0);
    const beltStrip = new THREE.Mesh(new THREE.BoxGeometry(widthX * 0.72, 0.035, depthZ + 0.02), trimMat);
    beltStrip.position.set(0, 0.72, 0);
    car.add(fBumper, rBumper, beltStrip);

    // Glowing headlights (film.js auto-halos role='lamp' & name matches /lens|globe/)
    const lampMat = new THREE.MeshBasicMaterial({ color: '#fff3b8', toneMapped: false });
    const tailMat = new THREE.MeshBasicMaterial({ color: '#ff3b30', toneMapped: false });
    for (const sz of [-1, 1]) {
      const hl = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.08, 0.05, 16), lampMat);
      hl.rotation.z = Math.PI / 2;
      hl.position.set(-hw - 0.01, 0.50, sz * (depthZ * 0.34));
      hl.name = 'headlight_lens';
      hl.userData.role = 'lamp';
      car.add(hl);

      const tl = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.10, 0.22), tailMat);
      tl.position.set(hw + 0.01, 0.54, sz * (depthZ * 0.35));
      car.add(tl);

      // Side mirror
      const arm = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.04, 0.10), darkTrim);
      arm.position.set(-hw * 0.32, 0.79, sz * (depthZ * 0.50 + 0.04));
      const mir = extrudeBox(0.11, 0.08, 0.12, 0.03, paintMat, 0.015);
      mir.position.set(-hw * 0.30, 0.78, sz * (depthZ * 0.50 + 0.10));
      car.add(arm, mir);
    }

    // 4 wheels placed at wheel-well centers with hero wheel carrying chalk arc + valve
    const axleZ = depthZ * 0.44;
    const wFL = makeWheel(rimRadius, 0.22, { withChalk: true, valveAngle: 0.52 });
    wFL.group.position.set(-hw * 0.60, rimRadius, axleZ);
    const wFR = makeWheel(rimRadius, 0.22, { withChalk: false, valveAngle: 0.52 });
    wFR.group.position.set(-hw * 0.60, rimRadius, -axleZ);
    const wRL = makeWheel(rimRadius, 0.22, { withChalk: false, valveAngle: 1.9 });
    wRL.group.position.set(hw * 0.62, rimRadius, axleZ);
    const wRR = makeWheel(rimRadius, 0.22, { withChalk: false, valveAngle: 1.9 });
    wRR.group.position.set(hw * 0.62, rimRadius, -axleZ);
    car.add(wFL.group, wFR.group, wRL.group, wRR.group);

    let lastChalk = 1.0;
    car.group = car;
    car.heroWheel = wFL.group;
    car.wheels = [wFL, wFR, wRL, wRR];
    car.setChalkProgress = (p) => {
      const clamped = Math.max(0, Math.min(1, p));
      if (Math.abs(clamped - lastChalk) > 0.01 && wFL.chalkMesh) {
        wFL.chalkMesh.userData.drawChalk(clamped);
        lastChalk = clamped;
      }
    };
    car.quiverAt = (f, hitFrame, amp = 1.0) => {
      const d = f - hitFrame;
      if (d < 0 || d > 16) {
        car.rotation.z = 0;
        car.position.y = 0;
        return;
      }
      const decay = Math.exp(-d / 4.2);
      car.rotation.z = 0.018 * amp * decay * Math.sin(d * 2.1);
      car.position.y = -0.025 * amp * decay * Math.max(0, Math.cos(d * 1.9));
    };
    return car;
  }

  function kioskScreen({ width = 0.92, height = 0.62, title = 'STATUS', lines = [], accent = '#0ea5e9', tall = 1.55 } = {}) {
    const g = new THREE.Group();
    const standMat = pbr && pbr.metal ? pbr.metal('iron') : toon('#475569');
    const bezelMat = toon('#1e293b');
    const effTall = Number(tall);
    if (effTall > 0.05) {
      // Lathe tapered post only when free-standing (`tall > 0`)
      const lPts = [new THREE.Vector2(0.18, 0), new THREE.Vector2(0.16, 0.06), new THREE.Vector2(0.055, 0.14), new THREE.Vector2(0.045, effTall), new THREE.Vector2(0, effTall)];
      const post = new THREE.Mesh(new THREE.LatheGeometry(lPts, 18), standMat);
      post.castShadow = true;
      g.add(post);
    }

    const frame = extrudeBox(width + 0.10, height + 0.10, 0.09, 0.04, bezelMat, 0.02);
    const yMid = effTall > 0.05 ? effTall : 0.0;
    frame.position.set(0, yMid - height * 0.5 - 0.05, 0);
    g.add(frame);

    const cv = document.createElement('canvas');
    cv.width = 512; cv.height = 320;
    const c2 = cv.getContext('2d');
    const tex = new THREE.CanvasTexture(cv);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 4;

    const redraw = (tStr, rows, acc = accent) => {
      if (tStr && typeof tStr === 'object' && !Array.isArray(tStr)) {
        const obj = tStr;
        tStr = obj.title ?? obj.label ?? obj.header ?? title;
        rows = obj.lines ?? obj.rows ?? rows;
        acc = obj.accent ?? acc;
      }
      c2.fillStyle = '#08121f';
      c2.fillRect(0, 0, 512, 320);
      c2.fillStyle = acc;
      c2.fillRect(0, 0, 512, 56);
      c2.fillStyle = '#ffffff';
      c2.font = 'bold 28px monospace';
      c2.fillText(String(tStr || '').slice(0, 26), 18, 38);
      c2.font = 'bold 22px monospace';
      const rowList = Array.isArray(rows) ? rows : (rows != null && rows !== '' ? String(rows).split(/\r?\n/) : []);
      rowList.slice(0, 5).forEach((ln, idx) => {
        c2.fillStyle = idx === 0 ? '#ffd166' : '#e2e8f0';
        c2.fillText(String(ln).slice(0, 36), 20, 102 + idx * 42);
      });
      c2.strokeStyle = acc;
      c2.lineWidth = 5;
      c2.strokeRect(4, 4, 504, 312);
      tex.needsUpdate = true;
    };
    redraw(title, lines, accent);

    const screenMesh = new THREE.Mesh(
      new THREE.PlaneGeometry(width, height),
      new THREE.MeshBasicMaterial({ map: tex, toneMapped: false, side: THREE.DoubleSide })
    );
    screenMesh.position.set(0, yMid, 0.049);
    g.add(screenMesh);
    g.group = g;
    g.screenMesh = screenMesh;
    g.tex = tex;
    g.redraw = redraw;
    return g;
  }

  function desk({ width = 1.65, depth = 0.82, height = 0.76, color = '#9c6b3e' } = {}) {
    const g = new THREE.Group();
    const woodMat = relief ? relief('wood', color, { scale: 1.3 }) : toon(color);
    const legMat = pbr && pbr.metal ? pbr.metal('iron') : toon('#334155');
    const top = extrudeBox(width, 0.065, depth, 0.04, woodMat, 0.015);
    top.position.set(0, height - 0.065, 0);
    g.add(top);
    const cab = extrudeBox(width * 0.34, height - 0.14, depth * 0.84, 0.03, woodMat, 0.012);
    cab.position.set(width * 0.30, 0.08, 0);
    g.add(cab);
    for (const sx of [-1, 1]) {
      for (const sz of [-1, 1]) {
        const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.026, 0.018, height - 0.05, 12), legMat);
        leg.position.set(sx * (width * 0.44), (height - 0.05) * 0.5, sz * (depth * 0.40));
        leg.castShadow = true;
        g.add(leg);
      }
    }
    g.group = g;
    return g;
  }

  function parkingMeter({ height = 1.38, label = '2H LIMIT' } = {}) {
    const g = new THREE.Group();
    const steel = pbr && pbr.metal ? pbr.metal('steel') : toon('#94a3b8');
    const postPts = [new THREE.Vector2(0.11, 0), new THREE.Vector2(0.07, 0.06), new THREE.Vector2(0.042, 0.14), new THREE.Vector2(0.04, height - 0.25), new THREE.Vector2(0, height - 0.25)];
    const post = new THREE.Mesh(new THREE.LatheGeometry(postPts, 16), steel);
    post.castShadow = true;
    g.add(post);

    const head = extrudeBox(0.24, 0.34, 0.14, 0.06, toon('#475569'), 0.02);
    head.position.set(0, height - 0.32, 0);
    g.add(head);

    const dome = new THREE.Mesh(new THREE.SphereGeometry(0.11, 16, 12, 0, Math.PI * 2, 0, Math.PI * 0.5), steel);
    dome.position.set(0, height + 0.02, 0);
    g.add(dome);

    const cv = document.createElement('canvas');
    cv.width = 256; cv.height = 192;
    const c2 = cv.getContext('2d');
    const tex = new THREE.CanvasTexture(cv);
    tex.colorSpace = THREE.SRGBColorSpace;
    const redraw = (flagText = label, expired = false) => {
      c2.fillStyle = '#e2e8f0';
      c2.fillRect(0, 0, 256, 192);
      c2.fillStyle = expired ? '#dc2626' : '#16a34a';
      c2.fillRect(18, 22, 220, 74);
      c2.fillStyle = '#ffffff';
      c2.font = 'bold 30px monospace';
      c2.fillText(expired ? 'EXPIRED' : String(flagText).slice(0, 12), 28, 70);
      c2.fillStyle = '#0f172a';
      c2.font = 'bold 26px monospace';
      c2.fillText('00:00', 76, 150);
      tex.needsUpdate = true;
    };
    redraw(label, false);
    const face = new THREE.Mesh(new THREE.PlaneGeometry(0.17, 0.13), new THREE.MeshBasicMaterial({ map: tex, toneMapped: false }));
    face.position.set(0, height - 0.14, 0.075);
    g.add(face);
    g.group = g;
    g.redraw = redraw;
    return g;
  }

  function quiverMesh(obj, f, hitFrame, amp = 1.0, frames = 14) {
    if (!obj) return 0;
    const d = f - hitFrame;
    if (d < 0 || d > frames) return 0;
    const decay = Math.exp(-d / 4.2);
    obj.rotation.z = 0.045 * amp * decay * Math.sin(d * 2.1);
    return 0;
  }

  function bird({ scale = 1.0, bodyColor = '#46372d', beakColor = '#e09f3e', tag = '' } = {}) {
    // Grounded 3-part animated bird/emu rig (origin cleanly at y=0 ground contact!)
    const g = new THREE.Group();
    const featMat = relief ? relief('mud', bodyColor, { scale: 2.6 }) : toon(bodyColor);
    const legMat = pbr && pbr.metal ? pbr.metal('iron') : toon('#64748b');
    const beakMat = toon(beakColor);
    const eyeMat = new THREE.MeshBasicMaterial({ color: '#111827', toneMapped: false });
    const glintMat = new THREE.MeshBasicMaterial({ color: '#ffffff', toneMapped: false });

    const legs = [];
    for (const sx of [-1, 1]) {
      const legGrp = new THREE.Group();
      legGrp.position.set(0, 0.72, sx * 0.14);
      const shin = new THREE.Mesh(new THREE.CylinderGeometry(0.042, 0.032, 0.72, 10), legMat);
      shin.position.y = -0.36;
      shin.castShadow = true;
      legGrp.add(shin);
      // 3 splayed toes planted flush at y=0
      for (const ang of [-0.4, 0, 0.4]) {
        const toe = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.03, 0.04), legMat);
        toe.position.set(-0.07, -0.705, Math.sin(ang) * 0.05);
        toe.rotation.y = ang;
        legGrp.add(toe);
      }
      g.add(legGrp);
      legs.push(legGrp);
    }

    // Plump Lathe feathered body + shaggy plumage tufts + tail
    const bodyPts = [
      new THREE.Vector2(0.01, 0.0),
      new THREE.Vector2(0.28, 0.12),
      new THREE.Vector2(0.42, 0.36),
      new THREE.Vector2(0.40, 0.66),
      new THREE.Vector2(0.22, 0.90),
      new THREE.Vector2(0.02, 0.96),
    ];
    const torso = new THREE.Mesh(new THREE.LatheGeometry(bodyPts, 18), featMat);
    torso.rotation.z = Math.PI * 0.34;
    torso.position.set(0.32, 0.78, 0);
    torso.scale.set(1.0, 1.0, 0.85);
    torso.castShadow = true;
    torso.receiveShadow = true;
    g.add(torso);

    const tail = new THREE.Mesh(new THREE.ConeGeometry(0.24, 0.44, 12), featMat);
    tail.rotation.z = -Math.PI * 0.58;
    tail.position.set(0.56, 0.98, 0);
    g.add(tail);

    const neckPivot = new THREE.Group();
    neckPivot.position.set(-0.22, 1.18, 0);
    const neckCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(0, 0, 0),
      new THREE.Vector3(-0.08, 0.34, 0),
      new THREE.Vector3(-0.02, 0.66, 0),
      new THREE.Vector3(-0.14, 0.92, 0),
    ]);
    const neck = new THREE.Mesh(new THREE.TubeGeometry(neckCurve, 14, 0.095, 10, false), featMat);
    neck.castShadow = true;
    neckPivot.add(neck);

    const head = new THREE.Mesh(new THREE.SphereGeometry(0.145, 16, 12), featMat);
    head.position.set(-0.16, 0.96, 0);
    head.castShadow = true;
    neckPivot.add(head);

    const beak = new THREE.Mesh(new THREE.ConeGeometry(0.055, 0.22, 10), beakMat);
    beak.rotation.z = Math.PI * 0.52;
    beak.position.set(-0.34, 0.93, 0);
    neckPivot.add(beak);

    for (const sz of [-1, 1]) {
      const eye = new THREE.Mesh(new THREE.SphereGeometry(0.028, 10, 8), eyeMat);
      eye.position.set(-0.24, 1.0, sz * 0.11);
      const gl = new THREE.Mesh(new THREE.SphereGeometry(0.011, 8, 6), glintMat);
      gl.position.set(-0.255, 1.012, sz * 0.125);
      neckPivot.add(eye, gl);
    }
    if (tag) {
      const badge = extrudeBox(0.36, 0.18, 0.04, 0.03, toon('#f59e0b'), 0.01);
      badge.position.set(0.05, 1.25, 0);
      neckPivot.add(badge);
    }
    g.add(neckPivot);
    g.scale.setScalar(Math.max(0.25, scale));
    g.group = g;
    g.neckPivot = neckPivot;
    g.legs = legs;
    g.step = (t, speed = 7.0) => {
      const ph = t * speed;
      legs[0].rotation.z = Math.sin(ph) * 0.34;
      legs[1].rotation.z = -Math.sin(ph) * 0.34;
      neckPivot.rotation.z = Math.sin(ph * 0.5) * 0.16;
      torso.position.y = 0.78 + Math.abs(Math.sin(ph)) * 0.05;
    };
    return g;
  }

  function truck({ color = '#4d5d2b', wheelRadius = 0.36, label = 'ARMY' } = {}) {
    const g = new THREE.Group();
    const paint = toon(color);
    const wood = relief ? relief('wood', '#7c532c', { scale: 1.4 }) : toon('#7c532c');
    const steel = pbr && pbr.metal ? pbr.metal('steel') : toon('#94a3b8');
    const glass = new THREE.MeshToonMaterial({ color: '#1e3a5f', transparent: true, opacity: 0.88 });

    // Cab & chassis flush above wheel clearance
    const chassis = extrudeBox(3.85, 0.24, 1.68, 0.04, toon('#1f2937'), 0.02);
    chassis.position.set(0, 0.34, 0);
    const cab = extrudeBox(1.42, 1.18, 1.62, 0.08, paint, 0.04);
    cab.position.set(-1.12, 0.54, 0);
    const hood = extrudeBox(0.76, 0.56, 1.54, 0.06, paint, 0.03);
    hood.position.set(-1.72, 0.54, 0);
    const wind = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.48, 1.44), glass);
    wind.position.set(-1.46, 1.36, 0);
    wind.rotation.z = 0.26;
    const bed = extrudeBox(2.26, 0.72, 1.68, 0.05, wood, 0.025);
    bed.position.set(0.80, 0.56, 0);
    g.add(chassis, cab, hood, wind, bed);

    const lampMat = new THREE.MeshBasicMaterial({ color: '#fff3b8', toneMapped: false });
    for (const sz of [-1, 1]) {
      const hl = new THREE.Mesh(new THREE.CylinderGeometry(0.085, 0.085, 0.06, 14), lampMat);
      hl.rotation.z = Math.PI / 2;
      hl.position.set(-2.12, 0.76, sz * 0.54);
      hl.name = 'headlight_lens';
      hl.userData.role = 'lamp';
      g.add(hl);
    }
    if (label) {
      const cv = document.createElement('canvas');
      cv.width = 256; cv.height = 96;
      const c2 = cv.getContext('2d');
      c2.fillStyle = color; c2.fillRect(0, 0, 256, 96);
      c2.strokeStyle = '#facc15'; c2.lineWidth = 6; c2.strokeRect(4, 4, 248, 88);
      c2.fillStyle = '#fef08a'; c2.font = 'bold 42px sans-serif'; c2.textAlign = 'center';
      c2.fillText(String(label).slice(0, 10), 128, 62);
      const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace;
      const plate = new THREE.Mesh(new THREE.PlaneGeometry(0.82, 0.30), new THREE.MeshBasicMaterial({ map: tex, toneMapped: false, side: THREE.DoubleSide }));
      plate.position.set(-1.05, 0.88, 0.83);
      g.add(plate);
    }
    const wAX = 0.82;
    const wheels = [];
    for (const wx of [-1.42, 0.42, 1.32]) {
      for (const sz of [-1, 1]) {
        const w = makeWheel(wheelRadius, 0.24, { withChalk: false });
        w.group.position.set(wx, wheelRadius, sz * wAX);
        w.group.name = (wx > 1.0 && sz > 0) ? 'truck_wheel_rear' : 'truck_wheel';
        g.add(w.group);
        wheels.push(w.group);
      }
    }
    g.wheels = wheels;
    g.rearWheel = wheels[wheels.length - 1] || null;
    g.group = g;
    g.quiverAt = (f, hitFrame, amp = 1.0) => quiverMesh(g, f, hitFrame, amp);
    return g;
  }

  function cottage({ width = 3.6, height = 2.9, depth = 2.8, wallColor = '#efe7d6', roofColor = '#b45309', signText = '' } = {}) {
    const g = new THREE.Group();
    const plaster = relief ? relief('plaster', wallColor, { scale: 1.5 }) : toon(wallColor);
    const brick = relief ? relief('brick', '#9a4f38', { scale: 1.4 }) : toon('#9a4f38');
    const wood = relief ? relief('wood', '#5c3c22', { scale: 1.3 }) : toon('#5c3c22');
    const roofMat = relief ? relief('tile', roofColor, { scale: 1.4 }) : toon(roofColor);

    const body = extrudeBox(width, height, depth, 0.04, plaster, 0.02);
    const plinth = extrudeBox(width + 0.12, 0.55, depth + 0.12, 0.02, brick, 0.01);
    const roof = new THREE.Mesh(new THREE.ConeGeometry(Math.max(width, depth) * 0.78, 1.55, 4), roofMat);
    roof.position.set(0, height + 0.72, 0);
    roof.rotation.y = Math.PI / 4;
    roof.castShadow = true;
    const chimney = extrudeBox(0.42, 1.15, 0.42, 0.02, brick, 0.01);
    chimney.position.set(-width * 0.28, height + 0.25, 0.25);
    const door = extrudeBox(width * 0.24, height * 0.56, 0.08, 0.02, wood, 0.01);
    door.position.set(-width * 0.22, 0, depth * 0.5 + 0.03);
    const winGlow = new THREE.Mesh(new THREE.PlaneGeometry(width * 0.28, height * 0.26), new THREE.MeshBasicMaterial({ color: '#fde68a', toneMapped: false }));
    winGlow.position.set(width * 0.22, height * 0.52, depth * 0.5 + 0.05);
    g.add(body, plinth, roof, chimney, door, winGlow);
    if (signText) {
      const cv = document.createElement('canvas');
      cv.width = 256; cv.height = 64;
      const c2 = cv.getContext('2d');
      c2.fillStyle = '#3f2a1d'; c2.fillRect(0, 0, 256, 64);
      c2.fillStyle = '#fef3c7'; c2.font = 'bold 28px serif'; c2.textAlign = 'center'; c2.textBaseline = 'middle';
      c2.fillText(String(signText).slice(0, 12), 128, 32);
      const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace;
      const sg = new THREE.Mesh(new THREE.PlaneGeometry(width * 0.48, 0.34), new THREE.MeshBasicMaterial({ map: tex, toneMapped: false }));
      sg.position.set(0, height * 0.84, depth * 0.5 + 0.06);
      g.add(sg);
    }
    g.group = g;
    return g;
  }

  function fountain({ radius = 1.45, waterColor = '#38bdf8' } = {}) {
    if (ctx.glbBank && ctx.glbBank.fountain) {
      const mdl = glbModel('fountain', { targetHeight: 1.75, toonify: true });
      if (mdl) { mdl.name = 'fountain'; return mdl; }
    }
    const g = new THREE.Group();
    const stone = relief ? relief('stone', '#cbd5e1', { scale: 1.5 }) : toon('#cbd5e1');
    const rimPts = [
      new THREE.Vector2(0, 0),
      new THREE.Vector2(radius, 0),
      new THREE.Vector2(radius, 0.48),
      new THREE.Vector2(radius * 0.86, 0.48),
      new THREE.Vector2(radius * 0.86, 0.22),
      new THREE.Vector2(0, 0.22),
    ];
    const basin = new THREE.Mesh(new THREE.LatheGeometry(rimPts, 24), stone);
    basin.castShadow = true;
    basin.receiveShadow = true;
    const water = new THREE.Mesh(
      new THREE.CylinderGeometry(radius * 0.84, radius * 0.84, 0.06, 24),
      new THREE.MeshStandardMaterial({ color: waterColor, roughness: 0.15, metalness: 0.2, transparent: true, opacity: 0.82 })
    );
    water.position.y = 0.36;
    const pillar = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.28, 1.05, 16), stone);
    pillar.position.y = 0.65;
    pillar.castShadow = true;
    const topBowl = new THREE.Mesh(new THREE.CylinderGeometry(0.55, 0.22, 0.24, 18), stone);
    topBowl.position.y = 1.22;
    g.add(basin, water, pillar, topBowl);
    g.name = 'fountain';
    g.group = g;
    return g;
  }

  function signBoard({ width = 1.45, height = 0.92, title = 'NOTICE', lines = [], accent = '#dc2626', standHeight = 1.65 } = {}) {
    return kioskScreen({ width, height, title, lines, accent, tall: standHeight });
  }

  function windowPane({ width = 2.2, height = 1.55, frameColor = '#451a03', cracked = false } = {}) {
    const g = new THREE.Group();
    const frameMat = toon(frameColor);
    const barT = 0.11;
    const top = extrudeBox(width + barT, barT, 0.14, 0.02, frameMat, 0.01);
    top.position.set(0, height * 0.5, 0);
    const bot = extrudeBox(width + barT, barT, 0.14, 0.02, frameMat, 0.01);
    bot.position.set(0, -height * 0.5, 0);
    const sideL = extrudeBox(barT, height + barT, 0.14, 0.02, frameMat, 0.01);
    sideL.position.set(-width * 0.5, -height * 0.5, 0);
    const sideR = extrudeBox(barT, height + barT, 0.14, 0.02, frameMat, 0.01);
    sideR.position.set(width * 0.5, -height * 0.5, 0);

    const cv = document.createElement('canvas');
    cv.width = 512; cv.height = 384;
    const c2 = cv.getContext('2d');
    const tex = new THREE.CanvasTexture(cv);
    tex.colorSpace = THREE.SRGBColorSpace;
    const drawGlass = (isCracked) => {
      c2.clearRect(0, 0, 512, 384);
      c2.fillStyle = isCracked ? 'rgba(147, 197, 253, 0.42)' : 'rgba(186, 230, 253, 0.34)';
      c2.fillRect(0, 0, 512, 384);
      c2.strokeStyle = 'rgba(255,255,255,0.45)';
      c2.lineWidth = 6;
      c2.beginPath(); c2.moveTo(40, 60); c2.lineTo(140, 260); c2.stroke();
      if (isCracked) {
        c2.strokeStyle = 'rgba(255, 255, 255, 0.94)';
        c2.lineWidth = 5;
        const cx = 256, cy = 192;
        for (let a = 0; a < 10; a++) {
          const ang = (a / 10) * Math.PI * 2;
          c2.beginPath();
          c2.moveTo(cx, cy);
          c2.lineTo(cx + Math.cos(ang) * 190, cy + Math.sin(ang) * 150);
          c2.stroke();
        }
        c2.beginPath(); c2.arc(cx, cy, 46, 0, Math.PI * 2); c2.stroke();
        c2.beginPath(); c2.arc(cx, cy, 98, 0, Math.PI * 2); c2.stroke();
      }
      tex.needsUpdate = true;
    };
    drawGlass(Boolean(cracked));
    const pane = new THREE.Mesh(
      new THREE.PlaneGeometry(width, height),
      new THREE.MeshBasicMaterial({ map: tex, transparent: true, side: THREE.DoubleSide, depthWrite: false })
    );
    pane.position.set(0, 0, 0);
    g.add(top, bot, sideL, sideR, pane);
    let lastCracked = Boolean(cracked);
    g.setCracked = (v) => {
      const next = Boolean(v);
      if (next !== lastCracked) {
        lastCracked = next;
        drawGlass(next);
      }
    };
    g.userData.setCracked = g.setCracked;
    g.name = 'diner_window';
    g.group = g;
    return g;
  }

  function wristwatch({ bandColor = '#475569', dialColor = '#f8fafc', scale = 1.0 } = {}) {
    const g = new THREE.Group();
    const metal = pbr && pbr.metal ? pbr.metal('steel') : toon('#cbd5e1');
    const strap = new THREE.Mesh(new THREE.TorusGeometry(0.068, 0.016, 8, 18), toon(bandColor));
    strap.rotation.y = Math.PI / 2;
    const face = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.055, 0.022, 16), metal);
    face.position.set(0, 0.068, 0);
    const dial = new THREE.Mesh(new THREE.CylinderGeometry(0.044, 0.044, 0.024, 16), toon(dialColor));
    dial.position.set(0, 0.069, 0);
    g.add(strap, face, dial);
    g.scale.setScalar(scale);
    g.name = 'wristwatch';
    g.group = g;
    return g;
  }

  function newsBoard({ headline = 'BREAKING NEWS', subhead = 'EXTRA EDITION', tag = 'PRESS' } = {}) {
    const g = new THREE.Group();
    const wood = relief ? relief('wood', '#7c532c', { scale: 1.3 }) : toon('#7c532c');
    const postL = extrudeBox(0.08, 1.52, 0.08, 0.02, wood, 0.01);
    postL.position.set(-0.42, 0, 0);
    const postR = extrudeBox(0.08, 1.52, 0.08, 0.02, wood, 0.01);
    postR.position.set(0.42, 0, 0);
    const frame = extrudeBox(1.06, 1.18, 0.09, 0.04, wood, 0.02);
    frame.position.set(0, 0.68, 0);
    g.add(postL, postR, frame);

    const cv = document.createElement('canvas');
    cv.width = 512; cv.height = 640;
    const c2 = cv.getContext('2d');
    const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 4;
    const redraw = (hl = headline, sub = subhead, tg = tag) => {
      c2.fillStyle = '#f5efe0'; c2.fillRect(0, 0, 512, 640);
      c2.strokeStyle = '#1c1917'; c2.lineWidth = 10; c2.strokeRect(10, 10, 492, 620);
      c2.fillStyle = '#b91c1c'; c2.fillRect(22, 22, 468, 72);
      c2.fillStyle = '#ffffff'; c2.font = 'bold 38px sans-serif'; c2.textAlign = 'center';
      c2.fillText(String(tg || 'NEWS').slice(0, 14), 256, 72);
      c2.fillStyle = '#111827'; c2.font = '900 42px sans-serif';
      const words = String(hl || '').toUpperCase().split(/\s+/);
      let l1 = '', l2 = '';
      for (const w of words) {
        if ((l1 + ' ' + w).trim().length <= 15) l1 = (l1 + ' ' + w).trim();
        else l2 = (l2 + ' ' + w).trim();
      }
      c2.fillText(l1.slice(0, 16), 256, 152);
      if (l2) c2.fillText(l2.slice(0, 16), 256, 202);
      c2.fillStyle = '#cbd5e1'; c2.fillRect(36, 228, 440, 210);
      c2.strokeStyle = '#334155'; c2.lineWidth = 4; c2.strokeRect(36, 228, 440, 210);
      c2.fillStyle = '#0f172a'; c2.font = 'bold 26px sans-serif';
      c2.fillText(String(sub || '').slice(0, 30), 256, 342);
      c2.fillStyle = '#475569';
      for (let i = 0; i < 4; i++) c2.fillRect(36, 466 + i * 32, i === 3 ? 280 : 440, 14);
      tex.needsUpdate = true;
    };
    redraw(headline, subhead, tag);
    const sheet = new THREE.Mesh(
      new THREE.PlaneGeometry(0.92, 1.06),
      new THREE.MeshBasicMaterial({ map: tex, toneMapped: false, side: THREE.DoubleSide })
    );
    sheet.position.set(0, 1.27, 0.052);
    g.add(sheet);
    g.group = g;
    g.redraw = redraw;
    return g;
  }

  function fence({ length = 3.2, height = 1.06, panels = 4 } = {}) {
    const g = new THREE.Group();
    const wood = relief ? relief('wood', '#6e4726', { scale: 1.3 }) : toon('#6e4726');
    const steel = pbr && pbr.metal ? pbr.metal('steel') : toon('#94a3b8');
    const stepX = length / Math.max(1, panels);
    for (let i = 0; i <= panels; i++) {
      const post = extrudeBox(0.11, height, 0.11, 0.02, wood, 0.015);
      post.position.set(-length * 0.5 + i * stepX, 0, 0);
      g.add(post);
    }
    for (const ry of [height * 0.34, height * 0.66, height * 0.90]) {
      const rail = new THREE.Mesh(new THREE.CylinderGeometry(0.022, 0.022, length, 8), steel);
      rail.rotation.z = Math.PI / 2;
      rail.position.set(0, ry, 0);
      g.add(rail);
    }
    g.group = g;
    g.setBuiltProgress = (p) => {
      const c = Math.max(0.01, Math.min(1, p));
      g.scale.y = c;
      g.visible = p > 0.02;
    };
    return g;
  }

  function crate({ width = 0.72, height = 0.56, depth = 0.72, label = 'GEAR', color = '#9a6534' } = {}) {
    const g = new THREE.Group();
    const wood = relief ? relief('wood', color, { scale: 1.4 }) : toon(color);
    const trim = pbr && pbr.metal ? pbr.metal('iron') : toon('#334155');
    const body = extrudeBox(width, height, depth, 0.03, wood, 0.02);
    body.position.set(0, 0, 0);
    const bandT = extrudeBox(width + 0.03, 0.06, depth + 0.03, 0.02, trim, 0.01);
    bandT.position.set(0, height - 0.08, 0);
    g.add(body, bandT);
    if (label) {
      const cv = document.createElement('canvas');
      cv.width = 256; cv.height = 128;
      const c2 = cv.getContext('2d');
      c2.fillStyle = color; c2.fillRect(0, 0, 256, 128);
      c2.strokeStyle = '#1c1917'; c2.lineWidth = 6; c2.strokeRect(4, 4, 248, 120);
      c2.fillStyle = '#fef3c7'; c2.font = 'bold 34px monospace'; c2.textAlign = 'center';
      c2.fillText(String(label).slice(0, 12), 128, 76);
      const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace;
      const lbl = new THREE.Mesh(new THREE.PlaneGeometry(width * 0.76, height * 0.52), new THREE.MeshBasicMaterial({ map: tex, toneMapped: false, side: THREE.DoubleSide }));
      lbl.position.set(0, height * 0.48, depth * 0.5 + 0.01);
      g.add(lbl);
    }
    g.group = g;
    return g;
  }

  function weldingTorch({ bodyColor = '#2563eb' } = {}) {
    const g = new THREE.Group();
    const gripMat = toon(bodyColor);
    const copperMat = pbr && pbr.metal ? pbr.metal('brass') : toon('#d97706');
    const nozzleMat = pbr && pbr.metal ? pbr.metal('iron') : toon('#475569');
    const glowMat = new THREE.MeshBasicMaterial({ color: '#fef08a', toneMapped: false });

    const handle = new THREE.Mesh(new THREE.CylinderGeometry(0.032, 0.038, 0.24, 10), gripMat);
    handle.position.set(0, 0.12, 0);
    handle.castShadow = true;
    const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.016, 0.022, 0.16, 10), nozzleMat);
    neck.position.set(0.04, 0.26, 0);
    neck.rotation.z = -0.55;
    const tip = new THREE.Mesh(new THREE.CylinderGeometry(0.011, 0.015, 0.06, 8), copperMat);
    tip.position.set(0.10, 0.31, 0);
    tip.rotation.z = -0.55;
    const bead = new THREE.Mesh(new THREE.SphereGeometry(0.022, 8, 8), glowMat);
    bead.name = 'torch_tip';
    bead.position.set(0.13, 0.33, 0);
    g.add(handle, neck, tip, bead);
    g.name = 'welding_torch';
    g.userData.tipOffset = [0.13, 0.33, 0];
    g.group = g;
    return g;
  }

  function coffeeMug({ color = '#f8fafc', liquidColor = '#451a03' } = {}) {
    const g = new THREE.Group();
    const ceramic = toon(color);
    const body = new THREE.Mesh(new THREE.CylinderGeometry(0.068, 0.056, 0.13, 14), ceramic);
    body.position.set(0, 0.065, 0);
    body.castShadow = true;
    const ear = new THREE.Mesh(new THREE.TorusGeometry(0.038, 0.011, 8, 14, Math.PI), ceramic);
    ear.position.set(0.064, 0.068, 0);
    ear.rotation.z = -Math.PI / 2;
    const roast = new THREE.Mesh(new THREE.CircleGeometry(0.058, 14), toon(liquidColor));
    roast.rotation.x = -Math.PI / 2;
    roast.position.set(0, 0.126, 0);
    g.add(body, ear, roast);
    g.name = 'coffee_mug';
    g.userData.tipOffset = [0, 0.14, 0];
    g.group = g;
    return g;
  }

  function wrenchTool({ color = '#94a3b8' } = {}) {
    const g = new THREE.Group();
    const steel = pbr && pbr.metal ? pbr.metal('steel') : toon(color);
    const shaft = extrudeBox(0.038, 0.28, 0.016, 0.006, steel, 0.004);
    shaft.position.set(0, 0.02, 0);
    const headRing = new THREE.Mesh(new THREE.TorusGeometry(0.042, 0.015, 8, 14, Math.PI * 1.45), steel);
    headRing.position.set(0, 0.30, 0);
    headRing.rotation.z = Math.PI * 0.25;
    g.add(shaft, headRing);
    g.name = 'wrench_tool';
    g.group = g;
    return g;
  }

  function tire({ radius = 0.42, width = 0.28, treadColor = '#111827', rimColor = '#cbd5e1', lugColor = '#ef4444' } = {}) {
    const g = new THREE.Group();
    const wObj = makeWheel(radius, width, {});
    const wheel = wObj.group || wObj;
    wheel.position.set(0, radius, 0);
    g.add(wheel);
    const lugMat = toon(lugColor);
    for (let i = 0; i < 5; i++) {
      const a = (i / 5) * Math.PI * 2;
      const lug = new THREE.Mesh(new THREE.CylinderGeometry(radius * 0.06, radius * 0.06, width + 0.06, 8), lugMat);
      lug.rotation.x = Math.PI / 2;
      lug.position.set(Math.cos(a) * radius * 0.22, radius + Math.sin(a) * radius * 0.22, 0);
      g.add(lug);
    }
    g.name = 'loose_tire';
    g.group = g;
    return g;
  }

  function streetShop({ width = 3.4, height = 3.6, depth = 2.6, wallColor = '#cbd5e1', roofColor = '#dc2626', signText = 'SHOP', snowCap = false } = {}) {
    const g = new THREE.Group();
    const wallMat = relief ? relief('brick', wallColor, { scale: 1.5 }) : toon(wallColor);
    const trimMat = toon('#1e293b');
    const winMat = new THREE.MeshBasicMaterial({ color: '#fde68a', toneMapped: false });

    const body = extrudeBox(width, height, depth, 0.06, wallMat, 0.04);
    g.add(body);

    const door = extrudeBox(width * 0.30, height * 0.44, 0.08, 0.02, trimMat, 0.01);
    door.position.set(-width * 0.22, 0, depth * 0.5 + 0.02);
    g.add(door);

    const win = new THREE.Mesh(new THREE.PlaneGeometry(width * 0.42, height * 0.26), winMat);
    win.position.set(width * 0.18, height * 0.32, depth * 0.5 + 0.04);
    g.add(win);

    const awning = extrudeBox(width * 0.92, 0.18, 0.72, 0.03, toon(roofColor), 0.02);
    awning.position.set(0, height * 0.52, depth * 0.5 + 0.25);
    awning.rotation.x = 0.22;
    g.add(awning);

    const roof = extrudeBox(width + 0.26, 0.32, depth + 0.26, 0.04, toon('#334155'), 0.03);
    roof.position.set(0, height - 0.04, 0);
    g.add(roof);

    if (snowCap) {
      const snowMat = toon('#f8fafc');
      const roofSnow = extrudeBox(width + 0.32, 0.22, depth + 0.32, 0.06, snowMat, 0.04);
      roofSnow.position.set(0, height + 0.14, 0);
      const awnSnow = extrudeBox(width * 0.90, 0.10, 0.68, 0.03, snowMat, 0.02);
      awnSnow.position.set(0, height * 0.52 + 0.12, depth * 0.5 + 0.26);
      awnSnow.rotation.x = 0.22;
      g.add(roofSnow, awnSnow);
    }

    if (signText) {
      const cv = document.createElement('canvas');
      cv.width = 512; cv.height = 128;
      const c2 = cv.getContext('2d');
      c2.fillStyle = '#0f172a'; c2.fillRect(0, 0, 512, 128);
      c2.strokeStyle = roofColor; c2.lineWidth = 8; c2.strokeRect(6, 6, 500, 116);
      c2.fillStyle = '#f8fafc'; c2.font = 'bold 54px sans-serif'; c2.textAlign = 'center'; c2.textBaseline = 'middle';
      c2.fillText(String(signText).slice(0, 14), 256, 64);
      const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace;
      const board = new THREE.Mesh(new THREE.PlaneGeometry(width * 0.72, 0.55), new THREE.MeshBasicMaterial({ map: tex, toneMapped: false }));
      board.position.set(0, height * 0.76, depth * 0.5 + 0.05);
      g.add(board);
    }
    g.group = g;
    return g;
  }

  function pineTree({ scale = 1.0, snowCap = false } = {}) {
    const g = new THREE.Group();
    const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.20, 0.9, 8), toon('#78350f'));
    trunk.position.y = 0.45;
    trunk.castShadow = true;
    g.add(trunk);
    const leafCol = snowCap ? '#14532d' : '#166534';
    const tiers = [
      { y: 1.35, r: 1.05, h: 1.35 },
      { y: 2.15, r: 0.80, h: 1.15 },
      { y: 2.85, r: 0.52, h: 0.95 },
    ];
    for (const tr of tiers) {
      const cone = new THREE.Mesh(new THREE.ConeGeometry(tr.r, tr.h, 10), toon(leafCol));
      cone.position.y = tr.y;
      cone.castShadow = true;
      g.add(cone);
      if (snowCap) {
        const cap = new THREE.Mesh(new THREE.ConeGeometry(tr.r * 0.76, tr.h * 0.48, 10), toon('#f8fafc'));
        cap.position.y = tr.y + tr.h * 0.26;
        g.add(cap);
      }
    }
    g.scale.setScalar(scale);
    g.group = g;
    return g;
  }

  function streetLamp({ height = 3.8, snowCap = false } = {}) {
    const g = new THREE.Group();
    const poleMat = pbr && pbr.metal ? pbr.metal('iron') : toon('#1e293b');
    const post = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.09, height, 10), poleMat);
    post.position.y = height * 0.5;
    post.castShadow = true;
    const arm = new THREE.Mesh(new THREE.BoxGeometry(0.65, 0.07, 0.07), poleMat);
    arm.position.set(0.28, height - 0.05, 0);
    const globe = new THREE.Mesh(new THREE.SphereGeometry(0.16, 12, 10), new THREE.MeshBasicMaterial({ color: '#fef08a', toneMapped: false }));
    globe.name = 'lamp_globe';
    globe.userData.role = 'lamp';
    globe.position.set(0.56, height - 0.16, 0);
    g.add(post, arm, globe);
    if (snowCap) {
      const cap = new THREE.Mesh(new THREE.BoxGeometry(0.66, 0.06, 0.14), toon('#f8fafc'));
      cap.position.set(0.28, height + 0.01, 0);
      g.add(cap);
    }
    g.group = g;
    return g;
  }

  function glbModel(nameOrKey, { targetHeight = 1.6, toonify = true, yaw = 0, tint = null } = {}) {
    const bank = ctx.glbBank || {};
    const k = String(nameOrKey || '').toLowerCase().trim();
    const proto = bank[k] || bank[k.replace(/_/g, '')];
    if (!proto) return null;
    const cloned = proto.clone(true);
    cloned.traverse(o => {
      if (!o.isMesh) return;
      o.castShadow = true;
      o.receiveShadow = true;
      if (toonify) {
        const applyMat = (m) => {
          if (!m) return toon(tint || '#cbd5e1');
          const colHex = tint || (m.color ? '#' + m.color.getHexString() : '#cbd5e1');
          const tMat = toon(colHex);
          if (m.map) { tMat.map = m.map; tMat.needsUpdate = true; }
          if (m.transparent) { tMat.transparent = true; tMat.opacity = m.opacity ?? 0.6; }
          return tMat;
        };
        o.material = Array.isArray(o.material) ? o.material.map(applyMat) : applyMat(o.material);
      }
    });
    const box = new THREE.Box3().setFromObject(cloned);
    const sz = new THREE.Vector3(); box.getSize(sz);
    const ctr = new THREE.Vector3(); box.getCenter(ctr);
    const sc = targetHeight / Math.max(0.05, sz.y);
    cloned.scale.setScalar(sc);
    cloned.position.set(-ctr.x * sc, -box.min.y * sc, -ctr.z * sc);
    const g = new THREE.Group();
    g.name = k || 'glb_model';
    if (yaw) cloned.rotation.y = yaw;
    g.add(cloned);
    g.group = g;
    return g;
  }

  function autoStoryGlbs(targetScene, anchors = {}, B2Tfn = null, { exclude = [] } = {}) {
    const bank = ctx.glbBank || {};
    const b2t = B2Tfn || ctx.B2T;
    const pre = Array.isArray(ctx && ctx.film && ctx.film.preload_glbs) ? ctx.film.preload_glbs : Object.keys(bank);
    const heightMap = {
      rocket: 2.15, helicopter: 1.35, airplane: 1.95, truck: 2.15, car_sedan: 1.55, boat: 1.65,
      fountain: 1.65, vault_safe: 1.55, bed: 1.05, sofa: 0.95, desk: 0.78, table: 0.78,
      bench: 0.85, door: 2.15, tv_screen: 1.35, camera_rig: 1.42, robot_drone: 0.88,
      microphone: 1.42, cat: 0.45, frog: 0.35, bird: 0.45, crown: 0.36, sword: 0.95,
      chest: 0.72, chair: 0.92, laptop: 0.38, box_crate: 0.65,
    };
    const skip = new Set((exclude || []).map(x => String(x).toLowerCase()));
    const curPlace = ctx && ctx.place ? ctx.place : null;
    const isIndoorPlace = Boolean(
      curPlace && (curPlace.light === 'interior' || /room|office|cabin|studio|hall|clinic|mall|diner|study|garage|precinct|cutaway/i.test(String(curPlace.sky_kind || '') + ' ' + String(curPlace.set || '')))
    );
    if (isIndoorPlace) {
      for (const ext of ['car_sedan', 'truck', 'airplane', 'helicopter', 'rocket', 'boat', 'fountain']) skip.add(ext);
    }
    if (anchors.airplane) skip.add('airplane');
    if (anchors.chair_seat) skip.add('chair');
    if (anchors.desk_center || anchors.desk) skip.add('desk');
    if (anchors.sofa_seat) skip.add('sofa');
    if (anchors.laptop) skip.add('laptop');
    if (anchors.truck || anchors.hero_vehicle) { skip.add('truck'); skip.add('car_sedan'); }
    if (anchors.fountain) skip.add('fountain');
    if (anchors.hospital_bed) skip.add('bed');
    skip.add('lamp_post');
    skip.add('tree_broadleaf');

    const slots = [
      [-2.35, 3.15, 0.0, 0.42],
      [2.35, 3.25, 0.0, -0.42],
      [-2.85, 4.10, 0.0, 0.30],
      [2.75, 4.15, 0.0, -0.30],
    ];
    const spawned = [];
    const animated = [];
    let sIdx = 0;
    for (const rawKey of pre) {
      const k = String(rawKey || '').toLowerCase().trim();
      if (!k || skip.has(k) || anchors[k] || !bank[k]) continue;
      if (sIdx >= slots.length) break;
      const [sx, sy, sz, yaw] = slots[sIdx++];
      const th = heightMap[k] || 1.35;
      const mdl = glbModel(k, { targetHeight: th, toonify: true, yaw });
      if (!mdl) continue;
      const baseZ = ['robot_drone', 'helicopter'].includes(k) ? 0.55 : sz;
      mdl.group.name = k;
      mdl.group.position.copy(b2t([sx, sy, baseZ]));
      targetScene.add(mdl.group);
      anchors[k] = [sx, sy, roundNum(baseZ + th * 0.45)];
      spawned.push(k);
      if (['robot_drone', 'helicopter', 'rocket', 'bird'].includes(k)) {
        const y0 = mdl.group.position.y;
        animated.push({ grp: mdl.group, y0, kind: k });
      }
    }
    return {
      spawned,
      update: (f, t) => {
        for (const it of animated) {
          it.grp.position.y = it.y0 + Math.sin(t * 2.4) * (it.kind === 'rocket' ? 0.14 : 0.08);
        }
      },
    };
  }
  function roundNum(v) { return Math.round(v * 1000) / 1000; }

  function layeredWindowCutaway({ width = 1.45, height = 1.85, holeRadius = 0.055, accent = '#38bdf8', layers = 3 } = {}) {
    const g = new THREE.Group();
    g.name = 'window_cutaway';
    const frameMat = toon('#334155');
    const bezelAccent = toon('#0284c7');
    const pedestal = new THREE.Mesh(new THREE.CylinderGeometry(0.98, 1.08, 0.22, 28), toon('#1e293b'));
    pedestal.position.y = 0.11;
    g.add(pedestal);

    const yc = 0.22 + height * 0.52;
    // Clean cutaway frame housing (non-overlapping top/bottom/sides to eliminate moire)
    const rimL = new THREE.Mesh(new THREE.BoxGeometry(0.14, height + 0.04, 0.42), frameMat);
    rimL.position.set(-width * 0.5 - 0.07, yc, 0);
    const rimR = new THREE.Mesh(new THREE.BoxGeometry(0.14, height + 0.04, 0.42), frameMat);
    rimR.position.set(width * 0.5 + 0.07, yc, 0);
    const rimT = new THREE.Mesh(new THREE.BoxGeometry(width + 0.28, 0.14, 0.42), frameMat);
    rimT.position.set(0, yc + height * 0.5 + 0.09, 0);
    const rimB = new THREE.Mesh(new THREE.BoxGeometry(width + 0.28, 0.14, 0.42), frameMat);
    rimB.position.set(0, yc - height * 0.5 - 0.09, 0);
    const lipB = new THREE.Mesh(new THREE.BoxGeometry(width, 0.04, 0.92), bezelAccent);
    lipB.position.set(0, yc - height * 0.5 - 0.01, 0);
    g.add(rimL, rimR, rimT, rimB, lipB);

    const paneMatOuter = new THREE.MeshStandardMaterial({ color: '#7dd3fc', emissive: '#0284c7', emissiveIntensity: 0.25, transparent: true, opacity: 0.58, roughness: 0.15, depthWrite: false });
    const paneMatMid = new THREE.MeshStandardMaterial({ color: '#bae6fd', emissive: '#0ea5e9', emissiveIntensity: 0.35, transparent: true, opacity: 0.45, roughness: 0.2, depthWrite: false });
    const paneMatInner = new THREE.MeshStandardMaterial({ color: '#f0f9ff', transparent: true, opacity: 0.32, roughness: 0.1, depthWrite: false });

    const outerPane = new THREE.Mesh(new THREE.BoxGeometry(width * 0.94, height * 0.92, 0.065), paneMatOuter);
    outerPane.name = 'outer_pane';
    outerPane.position.set(0, yc, -0.32);

    const midGrp = new THREE.Group();
    midGrp.name = 'middle_pane';
    const midPane = new THREE.Mesh(new THREE.BoxGeometry(width * 0.94, height * 0.92, 0.045), paneMatMid);
    const holeRing = new THREE.Mesh(
      new THREE.TorusGeometry(holeRadius * 1.4, holeRadius * 0.42, 12, 24),
      new THREE.MeshBasicMaterial({ color: '#fbbf24', toneMapped: false })
    );
    holeRing.name = 'tiny_pinhole';
    holeRing.position.set(0, -height * 0.26, 0.032);
    const holeCore = new THREE.Mesh(
      new THREE.CylinderGeometry(holeRadius * 0.85, holeRadius * 0.85, 0.07, 16),
      new THREE.MeshBasicMaterial({ color: '#fef08a', toneMapped: false })
    );
    holeCore.rotation.x = Math.PI / 2;
    holeCore.position.set(0, -height * 0.26, 0);
    midGrp.add(midPane, holeRing, holeCore);
    midGrp.position.set(0, yc, 0.0);

    const innerPane = new THREE.Mesh(new THREE.BoxGeometry(width * 0.94, height * 0.92, 0.03), paneMatInner);
    innerPane.name = 'inner_pane';
    innerPane.position.set(0, yc, 0.32);

    // Subtle stress fracture overlay on outer pane
    const crackGrp = new THREE.Group();
    const crackMat = new THREE.MeshBasicMaterial({ color: '#ef4444', toneMapped: false });
    for (let i = 0; i < 6; i++) {
      const ray = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.48, 0.075), crackMat);
      ray.rotation.z = (i / 6) * Math.PI + 0.3;
      crackGrp.add(ray);
    }
    crackGrp.position.copy(outerPane.position);
    crackGrp.visible = false;

    g.add(outerPane, midGrp, innerPane, crackGrp);

    g.setExplode = (u = 1.0) => {
      const k = Math.max(0.25, Math.min(1.6, u));
      outerPane.position.z = -0.42 * k;
      crackGrp.position.z = outerPane.position.z;
      innerPane.position.z = 0.42 * k;
    };
    g.setStress = (active = false, t = 0) => {
      crackGrp.visible = Boolean(active);
      paneMatOuter.emissive.set(active ? '#dc2626' : '#0284c7');
      paneMatOuter.emissiveIntensity = active ? 0.55 + 0.35 * Math.sin(t * 9) : 0.25;
      holeRing.scale.setScalar(1.0 + 0.18 * Math.sin(t * 6));
    };
    g.animate = (t, opts = {}) => {
      const explodeAmt = opts.explode != null ? opts.explode : (0.75 + 0.35 * Math.sin(t * 1.1));
      g.setExplode(explodeAmt);
      g.setStress(Boolean(opts.stress), t);
    };
    g.group = g;
    return g;
  }

  function flowParticles({ from = [0, 1.0, 0.55], to = [0, 1.0, -0.45], count = 16, color = '#38bdf8', speed = 1.3 } = {}) {
    const g = new THREE.Group();
    g.name = 'airflow_stream';
    const mat = new THREE.MeshBasicMaterial({ color, toneMapped: false });
    const geo = new THREE.SphereGeometry(0.032, 8, 8);
    const pts = [];
    for (let i = 0; i < count; i++) {
      const m = new THREE.Mesh(geo, mat);
      g.add(m);
      pts.push({ m, off: i / count, jitX: ((i % 3) - 1) * 0.03, jitY: (((i + 1) % 3) - 1) * 0.025 });
    }
    g.update = (f, t) => {
      for (const it of pts) {
        const u = ((t * speed) + it.off) % 1;
        const funnel = 1 - Math.sin(u * Math.PI) * 0.72;
        it.m.position.set(
          from[0] + (to[0] - from[0]) * u + it.jitX * funnel,
          from[1] + (to[1] - from[1]) * u + it.jitY * funnel,
          from[2] + (to[2] - from[2]) * u
        );
        const s = 0.75 + Math.sin(u * Math.PI) * 0.55;
        it.m.scale.setScalar(s);
      }
    };
    g.animate = (t) => g.update(0, t);
    g.group = g;
    return g;
  }

  function forceArrows({ count = 5, color = '#ef4444', yBase = 1.2, zStart = -0.85, zEnd = -0.35, flipDir = false } = {}) {
    const g = new THREE.Group();
    g.name = 'pressure_arrows';
    const mat = new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: 0.65, roughness: 0.3 });
    const arrows = [];
    for (let i = 0; i < count; i++) {
      const a = new THREE.Group();
      const shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.022, 0.022, 0.24, 8), mat);
      shaft.rotation.x = Math.PI / 2;
      const head = new THREE.Mesh(new THREE.ConeGeometry(0.055, 0.14, 10), mat);
      head.rotation.x = flipDir ? -Math.PI / 2 : Math.PI / 2;
      head.position.z = flipDir ? -0.17 : 0.17;
      a.add(shaft, head);
      const col = (i - (count - 1) * 0.5) * 0.28;
      const row = ((i % 2) - 0.5) * 0.34;
      a.position.set(col, yBase + row, zStart);
      g.add(a);
      arrows.push({ a, col, y: yBase + row, phase: i * 0.8 });
    }
    g.update = (f, t) => {
      for (const it of arrows) {
        const u = 0.5 + 0.5 * Math.sin(t * 4.5 + it.phase);
        it.a.position.z = zStart + (zEnd - zStart) * u;
      }
    };
    g.animate = (t) => g.update(0, t);
    g.group = g;
    return g;
  }

  async function loadNormalizedGlb(url, targetHeight = 1.6, { toonify = true } = {}) {
    // Offline glTF 2.0 binary (.glb) loader + Box3 floor & scale normalizer (y >= 0 grounded).
    const res = await fetch(url);
    if (!res.ok) throw new Error(`Failed to fetch GLB: ${url} (${res.status})`);
    const buf = await res.arrayBuffer();
    const dv = new DataView(buf);
    if (dv.getUint32(0, true) !== 0x46546C67) throw new Error('Invalid GLB magic header');
    const jsonLen = dv.getUint32(12, true);
    const json = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 20, jsonLen)));
    const binOff = 20 + jsonLen;
    const binSlice = dv.byteLength > binOff + 8 ? new Uint8Array(buf, binOff + 8, dv.getUint32(binOff, true)) : new Uint8Array(0);
    const COMP_ARR = { 5120: Int8Array, 5121: Uint8Array, 5122: Int16Array, 5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array };
    const TYPE_SZ = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 };
    const readAcc = idx => {
      const acc = json.accessors[idx], bv = json.bufferViews[acc.bufferView];
      const Ctor = COMP_ARR[acc.componentType], cnt = TYPE_SZ[acc.type] || 1;
      const off = (bv.byteOffset || 0) + (acc.byteOffset || 0);
      return { arr: new Ctor(binSlice.buffer, binSlice.byteOffset + off, acc.count * cnt), cnt };
    };
    const root = new THREE.Group();
    const matList = (json.materials || []).map(m => {
      const f = m?.pbrMetallicRoughness?.baseColorFactor || [0.8, 0.82, 0.85, 1];
      const col = new THREE.Color(f[0], f[1], f[2]);
      return toonify ? toon('#' + col.getHexString()) : new THREE.MeshStandardMaterial({ color: col });
    });
    for (const mdef of (json.meshes || [])) {
      for (const prim of (mdef.primitives || [])) {
        const geo = new THREE.BufferGeometry();
        if (prim.attributes?.POSITION != null) {
          const p = readAcc(prim.attributes.POSITION);
          geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(p.arr), p.cnt));
        }
        if (prim.attributes?.NORMAL != null) {
          const n = readAcc(prim.attributes.NORMAL);
          geo.setAttribute('normal', new THREE.BufferAttribute(new Float32Array(n.arr), n.cnt));
        } else {
          geo.computeVertexNormals();
        }
        if (prim.indices != null) {
          const ind = readAcc(prim.indices);
          geo.setIndex(new THREE.BufferAttribute(ind.arr, 1));
        }
        const mesh = new THREE.Mesh(geo, matList[prim.material] || toon('#94a3b8'));
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        root.add(mesh);
      }
    }
    const box = new THREE.Box3().setFromObject(root);
    const sz = new THREE.Vector3(); box.getSize(sz);
    const ctr = new THREE.Vector3(); box.getCenter(ctr);
    const scale = targetHeight / Math.max(0.05, sz.y);
    root.scale.setScalar(scale);
    root.position.set(-ctr.x * scale, -box.min.y * scale, -ctr.z * scale);
    const wrap = new THREE.Group();
    wrap.add(root);
    wrap.group = wrap;
    return wrap;
  }

  function flock({ count = 4, color = '#111827', radius = 2.8, height = 3.4 } = {}) {
    const g = new THREE.Group();
    const birds = [];
    const nBirds = Math.max(2, Math.min(8, count));
    for (let i = 0; i < nBirds; i++) {
      const b = bird({ scale: 0.55 + (i % 3) * 0.12, bodyColor: color, beakColor: '#f59e0b' });
      const ang = (i / nBirds) * Math.PI * 2;
      b.group.position.set(Math.cos(ang) * radius, height + (i % 2) * 0.55, Math.sin(ang) * (radius * 0.65));
      g.add(b.group);
      birds.push({ b, ang, phase: i * 1.4, r: radius * (0.75 + (i % 3) * 0.18), h: height + (i % 2) * 0.55 });
    }
    g.name = 'bird_flock';
    g.group = g;
    g.update = (f, t) => {
      for (const item of birds) {
        const a = item.ang + t * 0.85;
        item.b.group.position.set(Math.cos(a) * item.r, item.h + Math.sin(t * 3.5 + item.phase) * 0.22, Math.sin(a) * (item.r * 0.65));
        item.b.group.rotation.y = -a + Math.PI * 0.5;
        if (typeof item.b.flap === 'function') item.b.flap(t * 2.2 + item.phase);
      }
    };
    return g;
  }

  function chair({ seatColor = '#2563eb', frameColor = '#1e293b', seatHeight = 0.46, backHeight = 1.02 } = {}) {
    const g = new THREE.Group();
    const cushionMat = toon(seatColor);
    const frameMat = pbr && pbr.metal ? pbr.metal('iron') : toon(frameColor);
    const cushion = extrudeBox(0.56, 0.10, 0.54, 0.06, cushionMat, 0.02);
    cushion.name = 'chair_seat';
    cushion.position.set(0, seatHeight - 0.05, 0);
    g.add(cushion);

    const back = extrudeBox(0.54, backHeight - seatHeight, 0.10, 0.06, cushionMat, 0.02);
    back.name = 'chair_seat_back';
    back.position.set(0, seatHeight + 0.02, -0.22);
    g.add(back);

    const post = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.045, seatHeight - 0.06, 12), frameMat);
    post.name = 'chair_seat_post';
    post.position.set(0, (seatHeight - 0.06) * 0.5 + 0.04, 0);
    g.add(post);

    const baseHub = new THREE.Mesh(new THREE.CylinderGeometry(0.26, 0.28, 0.05, 16), frameMat);
    baseHub.name = 'chair_seat_base';
    baseHub.position.set(0, 0.03, 0);
    g.add(baseHub);

    g.name = 'chair_seat';
    g.group = g;
    return g;
  }

  function sofa({ width = 1.85, color = '#3b82f6' } = {}) {
    const g = new THREE.Group();
    const mat = toon(color);
    const trim = toon('#1e293b');
    const seatBase = extrudeBox(width, 0.38, 0.78, 0.08, mat, 0.03);
    seatBase.name = 'sofa_seat';
    seatBase.position.set(0, 0.06, 0);
    const back = extrudeBox(width, 0.56, 0.22, 0.07, mat, 0.03);
    back.name = 'sofa_seat_back';
    back.position.set(0, 0.36, -0.28);
    g.add(seatBase, back);
    for (const sx of [-1, 1]) {
      const arm = extrudeBox(0.20, 0.52, 0.78, 0.06, mat, 0.02);
      arm.name = 'sofa_seat_arm';
      arm.position.set(sx * (width * 0.5 - 0.08), 0.14, 0);
      const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.02, 0.08, 10), trim);
      leg.position.set(sx * (width * 0.42), 0.04, 0.28);
      g.add(arm, leg);
    }
    g.name = 'sofa_seat';
    g.group = g;
    return g;
  }

  function laptop({ color = '#475569', title = 'CODE.PY', mode = 'code' } = {}) {
    const g = new THREE.Group();
    const aluMat = pbr && pbr.metal ? pbr.metal('steel') : toon(color);
    const keyMat = toon('#0f172a');
    const base = extrudeBox(0.48, 0.028, 0.34, 0.02, aluMat, 0.008);
    base.position.set(0, 0, 0.02);
    const keys = new THREE.Mesh(new THREE.BoxGeometry(0.40, 0.008, 0.18), keyMat);
    keys.position.set(0, 0.029, -0.02);
    g.add(base, keys);

    const lidGrp = new THREE.Group();
    lidGrp.position.set(0, 0.025, -0.14);
    lidGrp.rotation.x = -0.22;
    const lidBack = extrudeBox(0.48, 0.32, 0.022, 0.02, aluMat, 0.006);
    lidBack.position.set(0, 0, 0);
    lidGrp.add(lidBack);

    const cv = document.createElement('canvas');
    cv.width = 512; cv.height = 340;
    const c2 = cv.getContext('2d');
    const tex = new THREE.CanvasTexture(cv);
    tex.colorSpace = THREE.SRGBColorSpace;
    const redraw = (hdr = title, m = mode, tick = 0) => {
      c2.fillStyle = m === 'game' ? '#1e1b4b' : '#0b1120';
      c2.fillRect(0, 0, 512, 340);
      c2.fillStyle = m === 'game' ? '#f97316' : '#0ea5e9';
      c2.fillRect(0, 0, 512, 46);
      c2.fillStyle = '#ffffff';
      c2.font = 'bold 26px monospace';
      c2.fillText(String(hdr || 'STUDIO').slice(0, 22), 16, 31);
      if (m === 'game') {
        const cols = ['#ef4444', '#facc15', '#22c55e', '#38bdf8', '#c084fc'];
        for (let i = 0; i < 6; i++) {
          c2.fillStyle = cols[i % cols.length];
          const px = 44 + ((i * 78 + Math.round(tick * 24)) % 410);
          const py = 92 + (i % 3) * 68;
          c2.beginPath(); c2.arc(px, py, 22, 0, 7); c2.fill();
        }
        c2.fillStyle = '#fef08a';
        c2.font = 'bold 34px sans-serif';
        c2.fillText('LEVEL UP! +999', 110, 298);
      } else {
        const snippet = ['def solve_time(t):', '  if fun: speed *= 12', '  return "3 HRS GONE!"', 'print(clock_status)'];
        snippet.forEach((ln, idx) => {
          c2.fillStyle = idx % 2 === 0 ? '#38bdf8' : '#4ade80';
          c2.font = 'bold 24px monospace';
          c2.fillText(ln, 22, 102 + idx * 54);
        });
      }
      tex.needsUpdate = true;
    };
    redraw(title, mode, 0);
    const scr = new THREE.Mesh(
      new THREE.PlaneGeometry(0.43, 0.27),
      new THREE.MeshBasicMaterial({ map: tex, toneMapped: false, side: THREE.DoubleSide })
    );
    scr.position.set(0, 0.16, 0.015);
    lidGrp.add(scr);
    g.add(lidGrp);
    g.group = g;
    g.redraw = redraw;
    g.animate = () => {};
    g.update = () => {};
    return g;
  }

  function gamingRig({ title = 'ARCADE QUEST', accent = '#ec4899' } = {}) {
    const g = new THREE.Group();
    const deskObj = desk({ width: 1.75, depth: 0.78, height: 0.76, color: '#334155' });
    g.add(deskObj.group);

    // Wide dual-bezel glowing gaming monitor on desk top
    const stand = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.14, 0.18, 14), toon('#1e293b'));
    stand.position.set(0, 0.85, -0.16);
    const frame = extrudeBox(1.18, 0.68, 0.08, 0.04, toon('#0f172a'), 0.02);
    frame.position.set(0, 0.90, -0.18);
    g.add(stand, frame);

    const cv = document.createElement('canvas');
    cv.width = 640; cv.height = 360;
    const c2 = cv.getContext('2d');
    const tex = new THREE.CanvasTexture(cv);
    tex.colorSpace = THREE.SRGBColorSpace;
    const redraw = (phase = 1, pulse = 0) => {
      const grad = c2.createLinearGradient(0, 0, 640, 360);
      grad.addColorStop(0, '#312e81');
      grad.addColorStop(1, '#7c3aed');
      c2.fillStyle = grad;
      c2.fillRect(0, 0, 640, 360);
      c2.fillStyle = '#06b6d4';
      c2.fillRect(0, 0, 640, 52);
      c2.fillStyle = '#ffffff';
      c2.font = 'bold 28px sans-serif';
      c2.fillText(String(title).slice(0, 22), 20, 36);
      const colors = ['#facc15', '#f97316', '#4ade80', '#f43f5e', '#38bdf8'];
      for (let i = 0; i < 8; i++) {
        c2.fillStyle = colors[i % colors.length];
        const x = 60 + ((i * 82 + Math.round(pulse * 35)) % 520);
        const y = 105 + Math.round(Math.sin(i + pulse * 0.4) * 45 + 65);
        c2.beginPath(); c2.arc(x, y, 24 + (i % 2) * 8, 0, 7); c2.fill();
      }
      c2.fillStyle = '#fef08a';
      c2.font = 'bold 40px sans-serif';
      c2.fillText(phase >= 2 ? '3 HOURS LATER!!' : 'JUST 5 MIN...', 145, 326);
      tex.needsUpdate = true;
    };
    redraw(1, 0);
    const scrMesh = new THREE.Mesh(
      new THREE.PlaneGeometry(1.06, 0.56),
      new THREE.MeshBasicMaterial({ map: tex, toneMapped: false, side: THREE.DoubleSide })
    );
    scrMesh.position.set(0, 1.24, -0.13);
    g.add(scrMesh);

    // Colorful RGB gaming controller on desk in front
    const padBody = extrudeBox(0.28, 0.055, 0.16, 0.05, toon('#0f172a'), 0.015);
    padBody.position.set(-0.08, 0.76, 0.14);
    const btnA = new THREE.Mesh(new THREE.SphereGeometry(0.022, 8, 8), new THREE.MeshBasicMaterial({ color: accent, toneMapped: false }));
    btnA.position.set(0.01, 0.815, 0.14);
    const btnB = new THREE.Mesh(new THREE.SphereGeometry(0.022, 8, 8), new THREE.MeshBasicMaterial({ color: '#22c55e', toneMapped: false }));
    btnB.position.set(-0.04, 0.815, 0.17);
    g.add(padBody, btnA, btnB);

    g.group = g;
    g.redraw = redraw;
    g.animate = () => {};
    g.update = () => {};
    return g;
  }

  function wallClock({ radius = 0.46, rimColor = '#1e293b', hour = 4.0, label = '' } = {}) {
    const g = new THREE.Group();
    const rim = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, 0.08, 28), toon(rimColor));
    rim.rotation.x = Math.PI / 2;
    const face = new THREE.Mesh(new THREE.CylinderGeometry(radius * 0.88, radius * 0.88, 0.09, 28), new THREE.MeshBasicMaterial({ color: '#fffdf7', toneMapped: false }));
    face.rotation.x = Math.PI / 2;
    face.position.z = 0.005;
    g.add(rim, face);

    for (let i = 0; i < 12; i++) {
      const a = (i / 12) * Math.PI * 2;
      const tick = new THREE.Mesh(
        new THREE.BoxGeometry(i % 3 === 0 ? 0.038 : 0.018, radius * (i % 3 === 0 ? 0.16 : 0.09), 0.02),
        toon('#0f172a')
      );
      tick.position.set(Math.sin(a) * radius * 0.72, Math.cos(a) * radius * 0.72, 0.052);
      tick.rotation.z = -a;
      g.add(tick);
    }

    const hourPivot = new THREE.Group();
    hourPivot.position.z = 0.060;
    const hrBar = new THREE.Mesh(new THREE.BoxGeometry(0.036, radius * 0.46, 0.018), toon('#0f172a'));
    hrBar.position.y = radius * 0.21;
    hourPivot.add(hrBar);

    const minPivot = new THREE.Group();
    minPivot.position.z = 0.068;
    const minBar = new THREE.Mesh(new THREE.BoxGeometry(0.024, radius * 0.68, 0.018), toon('#dc2626'));
    minBar.position.y = radius * 0.30;
    minPivot.add(minBar);

    const pin = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, 0.03, 12), toon('#eab308'));
    pin.rotation.x = Math.PI / 2;
    pin.position.z = 0.074;
    g.add(hourPivot, minPivot, pin);

    if (label) {
      const cv = document.createElement('canvas');
      cv.width = 256; cv.height = 64;
      const c2 = cv.getContext('2d');
      c2.fillStyle = '#0f172a'; c2.fillRect(0, 0, 256, 64);
      c2.fillStyle = '#fde047'; c2.font = 'bold 28px monospace'; c2.textAlign = 'center'; c2.textBaseline = 'middle';
      c2.fillText(String(label).slice(0, 12), 128, 32);
      const tx = new THREE.CanvasTexture(cv); tx.colorSpace = THREE.SRGBColorSpace;
      const tag = new THREE.Mesh(new THREE.PlaneGeometry(radius * 1.4, radius * 0.35), new THREE.MeshBasicMaterial({ map: tx, toneMapped: false }));
      tag.position.set(0, -radius * 1.24, 0.02);
      g.add(tag);
    }

    const setClockHours = (hVal) => {
      const h = Number(hVal || 0);
      hourPivot.rotation.z = -(h / 12.0) * Math.PI * 2;
      minPivot.rotation.z = -(h * Math.PI * 2);
    };
    setClockHours(hour);
    g.group = g;
    g.hourPivot = hourPivot;
    g.minPivot = minPivot;
    g.setClockHours = setClockHours;
    g.spinFast = (t, mult = 1.0) => setClockHours(4.0 + t * mult);
    g.animate = (t) => setClockHours(4.0 + t * 0.25);
    g.update = (f, t) => setClockHours(4.0 + t * 0.25);
    return g;
  }

  function gameWorldVfx({ count = 14 } = {}) {
    const g = new THREE.Group();
    const palette = ['#facc15', '#38bdf8', '#f43f5e', '#4ade80', '#c084fc', '#fb923c'];
    const items = [];
    for (let i = 0; i < count; i++) {
      const col = palette[i % palette.length];
      const mat = new THREE.MeshBasicMaterial({ color: col, toneMapped: false });
      const geo = i % 3 === 0
        ? new THREE.OctahedronGeometry(0.18, 0)
        : i % 3 === 1
        ? new THREE.TorusGeometry(0.16, 0.045, 8, 16)
        : new THREE.CylinderGeometry(0.16, 0.16, 0.05, 16);
      const m = new THREE.Mesh(geo, mat);
      const ang = (i / count) * Math.PI * 2;
      const rad = 1.85 + (i % 3) * 0.65;
      const baseH = 0.75 + (i % 4) * 0.55;
      m.position.set(Math.cos(ang) * rad, baseH, Math.min(-1.15, Math.sin(ang) * rad - 2.35));
      g.add(m);
      items.push({ m, ang, rad, baseH, ph: i * 0.9 });
    }
    g.group = g;
    g.update = (t) => {
      for (const it of items) {
        const a = it.ang + t * 1.45;
        it.m.position.set(Math.cos(a) * it.rad, it.baseH + Math.sin(t * 3.2 + it.ph) * 0.25, Math.min(-1.15, Math.sin(a) * it.rad - 2.35));
        it.m.rotation.x = t * 2.2 + it.ph;
        it.m.rotation.y = t * 2.8;
      }
    };
    return g;
  }

  function fromParts(parts = [], { name = 'custom_prop', scale = 1.0 } = {}) {
    const g = new THREE.Group();
    g.name = name;
    const nameLow = String(name || '').toLowerCase();
    // Never render primitive box+sphere mannequins for named humans/bystanders/drivers (2D cast puppets represent humans!)
    if (/(?:^|_)(?:driver|person|human|bystander|pedestrian|mechanic|worker|crowd|people|villager|shopper|commuter)(?:s|_|$)/i.test(nameLow)) {
      g.visible = false;
      g.group = g;
      g.animate = () => {};
      return g;
    }
    const animated = [];
    const list = Array.isArray(parts) ? parts : [];
    for (let i = 0; i < list.length; i++) {
      const sp = list[i] || {};
      const lblLow = String(sp.label || '').toLowerCase();
      // Never spawn raw sphere/box snowman blobs for human actors (2D puppets represent characters)
      if (/\b(?:driver|person|human|bystander|pedestrian|character|actor)\b|\b(?:head|body|torso|face|arm|leg)\b/.test(lblLow)) {
        continue;
      }
      const shape = String(sp.shape || 'box').toLowerCase();
      const col = sp.color || '#cbd5e1';
      const mat = sp.emissive
        ? new THREE.MeshStandardMaterial({
            color: col,
            emissive: sp.emissive,
            emissiveIntensity: sp.emissiveIntensity ?? 0.8,
            roughness: 0.4,
            transparent: sp.opacity != null && sp.opacity < 1.0,
            opacity: sp.opacity ?? 1.0,
          })
        : toon(col);
      let geo;
      if (shape === 'cylinder' || shape === 'stopwatch_dial' || shape === 'bucket_bowl') {
        geo = new THREE.CylinderGeometry(0.45, 0.45, 0.8, 16);
      } else if (shape === 'cone' || shape === 'tree' || shape === 'foliage_cluster') {
        geo = new THREE.ConeGeometry(0.55, 1.0, 12);
      } else if (shape === 'sphere' || shape === 'glow_halo' || shape === 'sun_disc' || shape === 'nebula_cloud') {
        geo = new THREE.SphereGeometry(0.5, 14, 10);
      } else if (shape === 'torus' || shape === 'ring' || shape === 'water_ripples') {
        geo = new THREE.TorusGeometry(0.5, 0.14, 10, 20);
      } else if (shape === 'arch') {
        geo = new THREE.TorusGeometry(0.55, 0.12, 8, 16, Math.PI);
      } else {
        geo = new THREE.BoxGeometry(0.8, 0.8, 0.8);
      }
      const sx = Number(sp.sx || 1.0), sy = Number(sp.sy || 1.0), sz = Number(sp.sz || 1.0);
      const isSteamCone = shape === 'cone' && (
        /steam|smoke|vapor|fume|cloud/.test(String(name).toLowerCase())
        || (/^(?:#f8fafc|#ffffff|#fff|#e2e8f0|#cbd5e1)$/i.test(String(col).trim()) && sy > sx * 2.2)
      );
      if (isSteamCone) {
        geo.dispose();
        geo = new THREE.SphereGeometry(0.24, 12, 10);
        const vaporMat = new THREE.MeshBasicMaterial({ color: '#e2e8f0', transparent: true, opacity: 0.28, depthWrite: false, toneMapped: false });
        const puff = new THREE.Mesh(geo, vaporMat);
        puff.scale.set(sx * 0.9, Math.max(0.6, sy * 0.45), sz * 0.9);
        const px = Number(sp.x || 0) * 0.45;
        const py = Math.max(0.12, Number(sp.y || 0.6) * 0.55);
        const pz = Number(sp.z || 0) * 0.18;
        puff.position.set(px, py, pz);
        g.add(puff);
        animated.push({ m: puff, motion: 'bob', basePos: puff.position.clone(), baseRot: puff.rotation.clone(), baseScale: puff.scale.clone() });
        continue;
      }
      const m = new THREE.Mesh(geo, mat);
      m.castShadow = true;
      m.receiveShadow = true;
      m.scale.set(sx, sy, sz);
      // Grounded 1:1 local proportions (compact offsets keep assemblies coherent)
      const px = Math.max(-2.2, Math.min(2.2, Number(sp.x || 0) * 0.65));
      const py = Math.max(0.08, Math.min(2.6, Number(sp.y || 0.5) * 0.72));
      const pz = Math.max(-1.4, Math.min(1.4, Number(sp.z || 0) * 0.45));
      m.position.set(px, py, pz);
      if (sp.rx) m.rotation.x = Number(sp.rx);
      if (sp.ry) m.rotation.y = Number(sp.ry);
      if (sp.rz) m.rotation.z = Number(sp.rz);
      if (sp.label && (shape === 'sign_board' || shape === 'screen' || shape === 'story_card' || shape === 'box')) {
        const cv = document.createElement('canvas');
        cv.width = 256; cv.height = 128;
        const c2 = cv.getContext('2d');
        c2.fillStyle = '#0f172a'; c2.fillRect(0, 0, 256, 128);
        c2.strokeStyle = '#38bdf8'; c2.lineWidth = 4; c2.strokeRect(4, 4, 248, 120);
        c2.fillStyle = '#f8fafc'; c2.font = 'bold 26px sans-serif'; c2.textAlign = 'center'; c2.textBaseline = 'middle';
        c2.fillText(String(sp.label).slice(0, 18), 128, 64);
        const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace;
        m.material = new THREE.MeshBasicMaterial({ map: tex, toneMapped: false });
      }
      g.add(m);
      animated.push({ m, motion: String(sp.motion || 'static').toLowerCase(), basePos: m.position.clone(), baseRot: m.rotation.clone(), baseScale: m.scale.clone() });
    }
    const box = new THREE.Box3().setFromObject(g);
    if (!box.isEmpty()) {
      for (const ch of g.children) ch.position.y -= box.min.y;
      for (const a of animated) a.basePos.y -= box.min.y;
    }
    g.scale.setScalar(scale);
    g.name = name;
    g.group = g;
    g.animate = (t) => {
      for (const a of animated) {
        if (a.motion === 'spin') a.m.rotation.y = a.baseRot.y + t * 2.5;
        else if (a.motion === 'bob' || a.motion === 'hover') a.m.position.y = a.basePos.y + Math.sin(t * 3.0) * 0.12;
        else if (a.motion === 'sway') a.m.rotation.z = a.baseRot.z + Math.sin(t * 2.4) * 0.14;
        else if (a.motion === 'pulse') a.m.scale.copy(a.baseScale).multiplyScalar(1 + 0.08 * Math.sin(t * 4.0));
        else if (a.motion === 'travel_x' || a.motion === 'fly_across') a.m.position.x = a.basePos.x + Math.sin(t * 1.8) * 0.85;
        else if (a.motion === 'orbit') { a.m.position.x = a.basePos.x + Math.cos(t * 1.8) * 0.35; a.m.position.z = a.basePos.z + Math.sin(t * 1.8) * 0.35; }
        else if (a.motion === 'shake_impact') a.m.rotation.z = a.baseRot.z + Math.sin(t * 22.0) * 0.08;
      }
    };
    return g;
  }

  function brainHolo({ scale = 1, pulseColor = '#38bdf8' } = {}) {
    const g = new THREE.Group();
    const brainMat = new THREE.MeshStandardMaterial({ color: '#f472b6', roughness: 0.45, metalness: 0.08, emissive: '#db2777', emissiveIntensity: 0.22 });
    const leftH = new THREE.Mesh(new THREE.SphereGeometry(0.24, 16, 12), brainMat);
    leftH.scale.set(0.88, 0.96, 1.18); leftH.position.set(-0.12, 0.48, 0);
    const rightH = new THREE.Mesh(new THREE.SphereGeometry(0.24, 16, 12), brainMat);
    rightH.scale.set(0.88, 0.96, 1.18); rightH.position.set(0.12, 0.48, 0);
    const ringMat = new THREE.MeshBasicMaterial({ color: pulseColor, transparent: true, opacity: 0.72, toneMapped: false });
    const ring1 = new THREE.Mesh(new THREE.TorusGeometry(0.42, 0.022, 8, 32), ringMat);
    ring1.position.set(0, 0.48, 0); ring1.rotation.x = Math.PI * 0.42;
    const base = new THREE.Mesh(new THREE.CylinderGeometry(0.26, 0.34, 0.14, 16), pbr && pbr.metal ? pbr.metal('iron') : toon('#1e293b'));
    base.position.set(0, 0.07, 0);
    g.add(base, leftH, rightH, ring1);
    g.scale.setScalar(scale);
    g.group = g;
    g.animate = (t) => {
      const bob = Math.sin(t * 2.8) * 0.06;
      leftH.position.y = 0.48 + bob; rightH.position.y = 0.48 + bob;
      ring1.position.y = 0.48 + bob; ring1.rotation.z = t * 1.4;
      ring1.scale.setScalar(1 + 0.08 * Math.sin(t * 4.2));
    };
    return g;
  }

  function shoppingCart({ scale = 1, filled = true } = {}) {
    const g = new THREE.Group();
    const metal = pbr && pbr.metal ? pbr.metal('chrome') : toon('#cbd5e1');
    const accent = toon('#ef4444');
    const basket = new THREE.Mesh(new THREE.BoxGeometry(0.84, 0.46, 0.54), metal);
    basket.position.set(0, 0.66, 0); basket.castShadow = true;
    const handle = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.08, 0.56), accent);
    handle.position.set(-0.48, 0.94, 0);
    const postL = new THREE.Mesh(new THREE.CylinderGeometry(0.028, 0.028, 0.56, 8), metal);
    postL.position.set(-0.42, 0.66, 0.24); postL.rotation.z = 0.18;
    const postR = postL.clone(); postR.position.z = -0.24;
    const wMat = toon('#111827');
    for (const [wx, wz] of [[-0.32, 0.24], [-0.32, -0.24], [0.32, 0.24], [0.32, -0.24]]) {
      const w = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.08, 0.05, 12), wMat);
      w.rotation.x = Math.PI / 2; w.position.set(wx, 0.08, wz); g.add(w);
    }
    const frameL = new THREE.Mesh(new THREE.BoxGeometry(0.76, 0.06, 0.06), metal);
    frameL.position.set(0, 0.22, 0.24);
    const frameR = frameL.clone(); frameR.position.z = -0.24;
    g.add(basket, handle, postL, postR, frameL, frameR);
    if (filled) {
      const box1 = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.26, 0.22), toon('#fbbf24')); box1.position.set(-0.14, 0.96, 0.08);
      const box2 = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.22, 0.24), toon('#38bdf8')); box2.position.set(0.16, 0.94, -0.06);
      const jar = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.09, 0.22, 10), toon('#22c55e')); jar.position.set(0.02, 0.95, 0.14);
      g.add(box1, box2, jar);
    }
    g.scale.setScalar(scale);
    g.group = g;
    return g;
  }

  function dualClocks({ scale = 1 } = {}) {
    const g = new THREE.Group();
    const fast = wallClock({ radius: 0.40, label: 'FUN', color: '#22c55e' });
    fast.position.set(-0.56, 0.55, 0);
    const slow = wallClock({ radius: 0.40, label: 'WAIT', color: '#f59e0b' });
    slow.position.set(0.56, 0.55, 0);
    g.add(fast, slow);
    g.scale.setScalar(scale);
    g.group = g;
    g.animate = (t) => {
      if (fast.animate) fast.animate(t * 7.5);
      if (slow.animate) slow.animate(t * 0.25);
    };
    return g;
  }

  function hospitalBed({ blanketColor = '#38bdf8' } = {}) {
    const g = new THREE.Group();
    const steel = pbr && pbr.metal ? pbr.metal('chrome') : toon('#cbd5e1');
    const frame = new THREE.Mesh(new THREE.BoxGeometry(1.95, 0.12, 0.95), steel);
    frame.position.set(0, 0.44, 0);
    const mattress = new THREE.Mesh(new THREE.BoxGeometry(1.88, 0.18, 0.88), toon('#f8fafc'));
    mattress.position.set(0, 0.58, 0);
    const blanket = new THREE.Mesh(new THREE.BoxGeometry(1.25, 0.19, 0.90), toon(blanketColor));
    blanket.position.set(-0.26, 0.59, 0);
    const pillow = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.10, 0.56), toon('#ffffff'));
    pillow.position.set(0.68, 0.70, 0);
    const headB = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.75, 0.96), toon('#94a3b8'));
    headB.position.set(0.95, 0.52, 0);
    for (const [lx, lz] of [[-0.86, 0.40], [-0.86, -0.40], [0.86, 0.40], [0.86, -0.40]]) {
      const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, 0.42, 8), steel);
      leg.position.set(lx, 0.21, lz); g.add(leg);
    }
    const monitorStand = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 1.35, 8), steel);
    monitorStand.position.set(0.85, 0.68, -0.62);
    const vitals = kioskScreen({ width: 0.48, height: 0.36, title: 'VITALS 98%' });
    vitals.position.set(0.85, 1.25, -0.58);
    g.add(frame, mattress, blanket, pillow, headB, monitorStand, vitals);
    g.group = g;
    return g;
  }

  function airplane({ bodyColor = '#f8fafc', stripeColor = '#2563eb', scale = 1.0 } = {}) {
    if (ctx.glbBank && (ctx.glbBank.airplane || ctx.glbBank.plane || ctx.glbBank.jet)) {
      const mdl = glbModel('airplane', { targetHeight: 1.75 * scale, toonify: true });
      if (mdl) return mdl;
    }
    const g = new THREE.Group();
    const whiteMat = toon(bodyColor);
    const accent = toon(stripeColor);
    const metal = pbr && pbr.metal ? pbr.metal('steel') : toon('#94a3b8');
    const fuse = new THREE.Mesh(new THREE.CapsuleGeometry(0.62, 4.4, 8, 16), whiteMat);
    fuse.rotation.z = Math.PI / 2;
    fuse.position.set(0, 1.35, 0);
    fuse.castShadow = true;
    const stripe = new THREE.Mesh(new THREE.BoxGeometry(4.2, 0.14, 1.26), accent);
    stripe.position.set(0, 1.38, 0);
    const wing = new THREE.Mesh(new THREE.BoxGeometry(1.15, 0.10, 5.4), toon('#e2e8f0'));
    wing.position.set(0.1, 1.15, 0); wing.rotation.y = 0.08;
    const tailFin = new THREE.Mesh(new THREE.BoxGeometry(0.95, 1.35, 0.10), accent);
    tailFin.position.set(-2.35, 2.05, 0);
    const tailWing = new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.08, 2.1), toon('#e2e8f0'));
    tailWing.position.set(-2.35, 1.48, 0);
    for (const ez of [-1.25, 1.25]) {
      const eng = new THREE.Mesh(new THREE.CylinderGeometry(0.24, 0.22, 0.78, 12), metal);
      eng.rotation.z = Math.PI / 2; eng.position.set(0.32, 0.96, ez); g.add(eng);
    }
    const winBand = new THREE.Mesh(new THREE.BoxGeometry(3.2, 0.14, 1.27), new THREE.MeshBasicMaterial({ color: '#0f172a' }));
    winBand.position.set(0.35, 1.56, 0);
    for (const [gx, gz] of [[1.45, 0], [-0.4, 0.65], [-0.4, -0.65]]) {
      const strut = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 0.85, 8), metal);
      strut.position.set(gx, 0.48, gz); g.add(strut);
      const wh = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.18, 0.12, 12), toon('#111827'));
      wh.rotation.x = Math.PI / 2; wh.position.set(gx, 0.18, gz); g.add(wh);
    }
    g.add(fuse, stripe, wing, tailFin, tailWing, winBand);
    g.scale.setScalar(scale);
    g.group = g;
    return g;
  }

  function mallShowcase({ title = 'FEATURED', accent = '#ec4899' } = {}) {
    const g = new THREE.Group();
    const ped = new THREE.Mesh(new THREE.BoxGeometry(1.15, 0.85, 0.75), toon('#f1f5f9'));
    ped.position.set(0, 0.425, 0); ped.castShadow = true;
    const glass = new THREE.Mesh(
      new THREE.BoxGeometry(1.08, 0.76, 0.68),
      new THREE.MeshBasicMaterial({ color: '#bae6fd', transparent: true, opacity: 0.34 })
    );
    glass.position.set(0, 1.23, 0);
    const item = new THREE.Mesh(new THREE.OctahedronGeometry(0.20, 0), new THREE.MeshStandardMaterial({ color: accent, emissive: accent, emissiveIntensity: 0.28, roughness: 0.2 }));
    item.position.set(0, 1.18, 0);
    const hdr = signBoard({ title, lines: ['NEW ARRIVAL'], accent, standHeight: 0.32 });
    hdr.position.set(0, 0.18, 0.38); hdr.scale.setScalar(0.55);
    g.add(ped, glass, item, hdr);
    g.group = g;
    g.animate = (t) => { item.rotation.y = t * 1.6; item.position.y = 1.18 + Math.sin(t * 2.5) * 0.05; };
    return g;
  }

  function escalator({ height = 2.6, length = 3.8 } = {}) {
    const g = new THREE.Group();
    const steel = pbr && pbr.metal ? pbr.metal('steel') : toon('#475569');
    const ang = Math.atan2(height, length);
    const diag = Math.hypot(height, length);
    const ramp = new THREE.Mesh(new THREE.BoxGeometry(diag, 0.28, 1.15), steel);
    ramp.position.set(0, height * 0.5, 0); ramp.rotation.z = ang;
    const railMat = new THREE.MeshBasicMaterial({ color: '#38bdf8', transparent: true, opacity: 0.38 });
    for (const rz of [-0.54, 0.54]) {
      const sideG = new THREE.Mesh(new THREE.BoxGeometry(diag, 0.68, 0.05), railMat);
      sideG.position.set(0, height * 0.5 + 0.44, rz); sideG.rotation.z = ang;
      const topRail = new THREE.Mesh(new THREE.BoxGeometry(diag, 0.08, 0.09), toon('#0f172a'));
      topRail.position.set(0, height * 0.5 + 0.78, rz); topRail.rotation.z = ang;
      g.add(sideG, topRail);
    }
    const steps = [];
    for (let i = 0; i < 10; i++) {
      const st = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.08, 0.96), toon('#94a3b8'));
      steps.push({ m: st, u0: i / 10 });
      g.add(st);
    }
    g.add(ramp);
    g.group = g;
    g.animate = (t) => {
      for (const s of steps) {
        const u = ((s.u0 + t * 0.18) % 1.0) - 0.5;
        s.m.position.set(u * length, height * 0.5 + u * height + 0.16, 0);
      }
    };
    return g;
  }

  function checkInCounter({ title = 'CHECK-IN A1', accent = '#0ea5e9' } = {}) {
    const g = new THREE.Group();
    const body = desk({ width: 2.6, depth: 0.95, height: 0.96, topColor: '#f8fafc', bodyColor: '#1e293b' });
    const scr = kioskScreen({ width: 1.5, height: 0.72, title, lines: ['FLIGHT 402  ON TIME', 'BOARDING GATE B4'], accent });
    scr.position.set(0, 2.05, -0.35);
    const belt = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.22, 0.72), toon('#0f172a'));
    belt.position.set(1.85, 0.11, 0);
    const bag = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.34, 0.32), toon('#ef4444'));
    bag.position.set(1.85, 0.39, 0);
    g.add(body, scr, belt, bag);
    g.group = g;
    return g;
  }

  function luggageCart({ scale = 1.0 } = {}) {
    const g = new THREE.Group();
    const steel = pbr && pbr.metal ? pbr.metal('chrome') : toon('#cbd5e1');
    const base = new THREE.Mesh(new THREE.BoxGeometry(0.95, 0.08, 0.58), steel);
    base.position.set(0, 0.16, 0);
    const handle = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.88, 0.54), steel);
    handle.position.set(-0.44, 0.60, 0);
    const b1 = new THREE.Mesh(new THREE.BoxGeometry(0.55, 0.42, 0.44), toon('#0284c7')); b1.position.set(0.05, 0.41, 0);
    const b2 = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.32, 0.38), toon('#f59e0b')); b2.position.set(0.05, 0.78, 0);
    for (const [wx, wz] of [[-0.36, 0.24], [-0.36, -0.24], [0.36, 0.24], [0.36, -0.24]]) {
      const w = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.07, 0.05, 10), toon('#111827'));
      w.rotation.x = Math.PI / 2; w.position.set(wx, 0.07, wz); g.add(w);
    }
    g.add(base, handle, b1, b2);
    g.scale.setScalar(scale);
    g.group = g;
    return g;
  }

  function shelfAisle({ width = 2.4, height = 2.1, title = 'AISLE 4' } = {}) {
    const g = new THREE.Group();
    const rack = new THREE.Mesh(new THREE.BoxGeometry(width, height, 0.56), toon('#334155'));
    rack.position.set(0, height * 0.5, 0); rack.castShadow = true;
    g.add(rack);
    const cols = ['#ef4444', '#38bdf8', '#22c55e', '#f59e0b', '#a855f7'];
    for (let row = 0; row < 3; row++) {
      const sy = 0.46 + row * 0.56;
      const plank = new THREE.Mesh(new THREE.BoxGeometry(width + 0.06, 0.05, 0.62), toon('#cbd5e1'));
      plank.position.set(0, sy, 0.04); g.add(plank);
      for (let col = 0; col < 5; col++) {
        const bx = -width * 0.38 + col * (width * 0.19);
        const item = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.32, 0.22), toon(cols[(row + col) % cols.length]));
        item.position.set(bx, sy + 0.19, 0.18); g.add(item);
      }
    }
    const hdr = new THREE.Mesh(new THREE.BoxGeometry(width * 0.72, 0.26, 0.12), toon('#0284c7'));
    hdr.position.set(0, height + 0.16, 0.15);
    g.add(hdr);
    g.group = g;
    return g;
  }

  function trafficSignal({ poleHeight = 3.25, openPanel = true, label = 'SIGNAL 04', blackoutStart = 0.0, blackoutEnd = 2.8 } = {}) {
    const g = new THREE.Group();
    g.name = 'traffic_light';
    const steelMat = pbr && pbr.metal ? pbr.metal('steel') : toon('#334155');
    const darkMat = toon('#0f172a');
    const basePlinth = new THREE.Mesh(new THREE.CylinderGeometry(0.24, 0.28, 0.22, 16), toon('#475569'));
    basePlinth.position.set(0, 0.11, 0);
    basePlinth.castShadow = true;
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.075, 0.09, poleHeight, 14), steelMat);
    pole.position.set(0, poleHeight * 0.5, 0);
    pole.castShadow = true;
    const arm = new THREE.Mesh(new THREE.BoxGeometry(0.72, 0.10, 0.10), steelMat);
    arm.position.set(-0.28, poleHeight - 0.12, 0);

    // Signal visor housing with Red / Amber / Green lenses facing camera (+Z)
    const housing = new THREE.Mesh(new THREE.BoxGeometry(0.46, 1.18, 0.34), darkMat);
    housing.position.set(-0.52, poleHeight - 0.52, 0.05);
    housing.castShadow = true;
    const backTrim = new THREE.Mesh(new THREE.BoxGeometry(0.54, 1.26, 0.08), toon('#facc15'));
    backTrim.position.set(-0.52, poleHeight - 0.52, -0.10);

    const makeLamp = (yOff, onCol, offCol) => {
      const visor = new THREE.Mesh(new THREE.CylinderGeometry(0.145, 0.145, 0.14, 18, 1, true, -Math.PI * 0.65, Math.PI * 1.3), darkMat);
      visor.rotation.x = Math.PI / 2;
      visor.position.set(-0.52, poleHeight + yOff, 0.24);
      const lensMat = new THREE.MeshStandardMaterial({ color: offCol, emissive: onCol, emissiveIntensity: 0.2, roughness: 0.25 });
      const lens = new THREE.Mesh(new THREE.CircleGeometry(0.12, 20), lensMat);
      lens.position.set(-0.52, poleHeight + yOff, 0.225);
      g.add(visor, lens);
      return lensMat;
    };
    const redMat = makeLamp(-0.18, '#ff2e2e', '#450a0a');
    const amberMat = makeLamp(-0.52, '#fbbf24', '#451a03');
    const greenMat = makeLamp(-0.86, '#22c55e', '#052e16');

    // Control junction cabinet at chest/waist height so hero can open & inspect internal gears
    const boxGrp = new THREE.Group();
    boxGrp.name = 'control_panel';
    boxGrp.position.set(0.18, 1.08, 0.16);
    const cabinet = new THREE.Mesh(new THREE.BoxGeometry(0.56, 0.72, 0.32), toon('#64748b'));
    cabinet.castShadow = true;
    const innerCavity = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.58, 0.06), darkMat);
    innerCavity.position.set(0, 0, 0.14);
    const gearA = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.11, 0.05, 12), toon('#f59e0b'));
    gearA.rotation.x = Math.PI / 2;
    gearA.position.set(-0.08, 0.09, 0.17);
    const gearB = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.08, 0.05, 10), toon('#38bdf8'));
    gearB.rotation.x = Math.PI / 2;
    gearB.position.set(0.09, -0.04, 0.17);
    const doorPivot = new THREE.Group();
    doorPivot.position.set(-0.24, 0, 0.17);
    const doorMesh = new THREE.Mesh(new THREE.BoxGeometry(0.48, 0.62, 0.04), toon('#94a3b8'));
    doorMesh.position.set(0.24, 0, 0);
    const hdrSign = kioskScreen({ width: 0.42, height: 0.18, title: label, lines: ['GRID SYNC'], accent: '#ef4444', tall: 0 });
    hdrSign.position.set(0.24, 0.14, 0.03);
    doorPivot.add(doorMesh, hdrSign);
    boxGrp.add(cabinet, innerCavity, gearA, gearB, doorPivot);

    g.add(basePlinth, pole, arm, housing, backTrim, boxGrp);
    g.group = g;
    const setLights = (r = false, a = false, gr = false) => {
      redMat.emissiveIntensity = typeof r === 'number' ? r : (r ? 1.8 : 0.08);
      amberMat.emissiveIntensity = typeof a === 'number' ? a : (a ? 1.5 : 0.08);
      greenMat.emissiveIntensity = typeof gr === 'number' ? gr : (gr ? 1.8 : 0.08);
    };
    g.setLights = setLights;
    g.setPhase = (phase) => {
      const p = String(phase || '').toLowerCase();
      if (p === 'off' || p === 'blackout') setLights(0.05, 0.05, 0.05);
      else if (p === 'amber' || p === 'yellow') setLights(0.1, 1.8, 0.08);
      else if (p === 'green') setLights(0.08, 0.08, 1.8);
      else setLights(1.8, 0.1, 0.08);
    };
    g.animate = (t) => {
      const inBlackout = t >= blackoutStart && t <= blackoutEnd;
      const pulse = 0.85 + 0.35 * Math.sin(t * 7.0);
      if (inBlackout) {
        // Brief blackout flicker -> stuck all-red warning state
        const flick = Math.sin(t * 28.0) > -0.2 ? 0.1 : 1.4;
        redMat.emissiveIntensity = flick;
        amberMat.emissiveIntensity = 0.05;
        greenMat.emissiveIntensity = 0.05;
      } else {
        const anomaly = t > blackoutEnd;
        redMat.emissiveIntensity = anomaly ? 1.8 * pulse : 1.6;
        amberMat.emissiveIntensity = anomaly && ((Math.floor(t * 2) % 2) === 0) ? 1.1 : 0.1;
        greenMat.emissiveIntensity = anomaly ? 0.15 : 0.08;
      }
      if (openPanel) {
        const swing = t > blackoutEnd * 0.8 ? -1.45 : -0.25;
        doorPivot.rotation.y = swing;
      }
      gearA.rotation.y = -t * 3.4;
      gearB.rotation.y = t * 4.8;
    };
    return g;
  }

  function mechanismCutaway({ title = 'INTERNAL MECHANISM', accent = '#38bdf8', labels = ['RELAY', 'TIMER', 'GEAR'], sparks = true } = {}) {
    const g = new THREE.Group();
    g.name = 'mechanism_cutaway';
    const steel = toon('#334155');
    const plinth = new THREE.Mesh(new THREE.CylinderGeometry(0.95, 1.05, 0.22, 24), toon('#1e293b'));
    plinth.position.set(0, 0.11, 0);
    const chassis = new THREE.Mesh(new THREE.BoxGeometry(1.78, 1.56, 0.54), steel);
    chassis.position.set(0, 1.04, -0.05);
    const cavity = new THREE.Mesh(new THREE.BoxGeometry(1.56, 1.24, 0.18), toon('#0f172a'));
    cavity.position.set(0, 1.02, 0.16);
    const bezel = new THREE.Mesh(new THREE.BoxGeometry(1.64, 1.32, 0.04), new THREE.MeshBasicMaterial({ color: accent, transparent: true, opacity: 0.28, depthWrite: false }));
    bezel.position.set(0, 1.02, 0.28);

    const makeGear = (rad, col, x, y, teeth) => {
      const gg = new THREE.Group();
      const rim = new THREE.Mesh(new THREE.CylinderGeometry(rad, rad, 0.08, teeth), toon(col));
      rim.rotation.x = Math.PI / 2;
      const hub = new THREE.Mesh(new THREE.CylinderGeometry(rad * 0.28, rad * 0.28, 0.12, 12), toon('#f8fafc'));
      hub.rotation.x = Math.PI / 2;
      gg.add(rim, hub);
      for (let i = 0; i < teeth; i++) {
        const ang = (i / teeth) * Math.PI * 2;
        const tooth = new THREE.Mesh(new THREE.BoxGeometry(rad * 0.24, rad * 0.26, 0.09), toon(col));
        tooth.position.set(Math.cos(ang) * (rad + 0.04), Math.sin(ang) * (rad + 0.04), 0);
        tooth.rotation.z = ang;
        gg.add(tooth);
      }
      gg.position.set(x, y, 0.23);
      return gg;
    };
    const gearA = makeGear(0.32, '#f59e0b', -0.34, 1.12, 10);
    const gearB = makeGear(0.22, accent, 0.20, 0.94, 8);
    const gearC = makeGear(0.16, '#ef4444', 0.48, 1.26, 7);

    const coil = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.11, 0.42, 14), new THREE.MeshStandardMaterial({ color: '#ef4444', emissive: '#ef4444', emissiveIntensity: 0.8 }));
    coil.position.set(-0.48, 0.66, 0.23);

    const hdr = kioskScreen({ width: 1.52, height: 0.34, title: String(title).slice(0, 22), lines: [labels.slice(0, 3).join(' • ')], accent, tall: 0 });
    hdr.position.set(0, 1.98, 0.24);

    const sparkMesh = new THREE.Mesh(
      new THREE.OctahedronGeometry(0.11, 0),
      new THREE.MeshBasicMaterial({ color: '#facc15', toneMapped: false })
    );
    sparkMesh.position.set(-0.08, 1.02, 0.27);
    sparkMesh.visible = Boolean(sparks);

    g.add(plinth, chassis, cavity, bezel, gearA, gearB, gearC, coil, hdr, sparkMesh);
    g.group = g;
    g.animate = (t) => {
      gearA.rotation.z = -t * 1.9;
      gearB.rotation.z = t * 2.75;
      gearC.rotation.z = -t * 3.8;
      coil.material.emissiveIntensity = 0.55 + 0.65 * Math.abs(Math.sin(t * 5.0));
      if (sparks) {
        sparkMesh.visible = Math.sin(t * 17.0) > 0.2;
        sparkMesh.rotation.y = t * 9.0;
        sparkMesh.scale.setScalar(0.75 + 0.55 * Math.abs(Math.sin(t * 11.0)));
      }
    };
    return g;
  }

  function submersible({ color = '#facc15', accent = '#38bdf8' } = {}) {
    const g = new THREE.Group();
    g.name = 'submersible';
    const hullMat = toon(color);
    const darkMat = toon('#1e293b');
    const domeMat = new THREE.MeshStandardMaterial({ color: accent, emissive: accent, emissiveIntensity: 0.45, roughness: 0.15, metalness: 0.25, transparent: true, opacity: 0.84 });
    const hull = new THREE.Mesh(new THREE.CapsuleGeometry(0.66, 1.45, 10, 20), hullMat);
    hull.rotation.z = Math.PI / 2;
    hull.position.set(0, 0.95, 0);
    hull.castShadow = true;
    const stripe = new THREE.Mesh(new THREE.CylinderGeometry(0.675, 0.675, 0.22, 20), darkMat);
    stripe.rotation.z = Math.PI / 2;
    stripe.position.set(-0.22, 0.95, 0);
    const cabinDome = new THREE.Mesh(new THREE.SphereGeometry(0.54, 18, 14), domeMat);
    cabinDome.position.set(0.78, 0.95, 0);
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.56, 0.075, 8, 22), darkMat);
    ring.rotation.y = Math.PI / 2;
    ring.position.set(0.70, 0.95, 0);
    // Glowing cyan side porthole windows facing +Z (camera side) & -Z
    const portGlow = new THREE.MeshStandardMaterial({ color: '#7dd3fc', emissive: '#38bdf8', emissiveIntensity: 0.85 });
    for (const px of [-0.45, 0.0, 0.42]) {
      for (const sgn of [1, -1]) {
        const bezel = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, 0.08, 16), darkMat);
        bezel.rotation.x = Math.PI / 2;
        bezel.position.set(px, 0.96, sgn * 0.63);
        const glass = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.11, 0.10, 14), portGlow);
        glass.rotation.x = Math.PI / 2;
        glass.position.set(px, 0.96, sgn * 0.64);
        g.add(bezel, glass);
      }
    }
    const conning = new THREE.Mesh(new THREE.CylinderGeometry(0.26, 0.32, 0.44, 16), darkMat);
    conning.position.set(-0.08, 1.70, 0);
    const radarMast = new THREE.Group();
    radarMast.position.set(-0.08, 1.98, 0);
    const mastPole = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.04, 0.24, 10), darkMat);
    const mastBar = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.07, 0.08), toon('#94a3b8'));
    mastBar.position.y = 0.12;
    radarMast.add(mastPole, mastBar);
    const skidL = new THREE.Mesh(new THREE.BoxGeometry(1.75, 0.10, 0.12), darkMat);
    skidL.position.set(0, 0.18, 0.46);
    const skidR = skidL.clone();
    skidR.position.z = -0.46;
    const propHub = new THREE.Group();
    propHub.position.set(-1.35, 0.95, 0);
    for (let i = 0; i < 4; i++) {
      const blade = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.48, 0.12), toon('#94a3b8'));
      blade.rotation.x = (i * Math.PI) / 2;
      propHub.add(blade);
    }
    const beamMat = new THREE.MeshBasicMaterial({ color: '#fef08a', transparent: true, opacity: 0.22, depthWrite: false, side: THREE.DoubleSide, toneMapped: false });
    const beam = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 1.05, 3.8, 16, 1, true), beamMat);
    beam.rotation.z = -Math.PI / 2;
    beam.position.set(2.85, 0.85, 0);
    const headLight = new THREE.SpotLight('#fef08a', 4.5, 14, 0.52, 0.45);
    headLight.position.set(1.18, 0.95, 0);
    const hlTgt = new THREE.Object3D();
    hlTgt.position.set(5.5, 0.65, 0);
    g.add(hull, stripe, cabinDome, ring, conning, radarMast, skidL, skidR, propHub, beam, headLight, hlTgt);
    headLight.target = hlTgt;
    g.group = g;
    g.animate = (t) => {
      propHub.rotation.x = t * 14.0;
      radarMast.rotation.y = t * 3.5;
      g.position.y = Math.sin(t * 1.45) * 0.14;
      g.rotation.z = Math.sin(t * 0.95) * 0.04;
      g.rotation.y = Math.sin(t * 0.55) * 0.08;
    };
    return g;
  }

  function pressureCutaway({ title = '1100 ATM CRUSH', accent = '#38bdf8', warnColor = '#ef4444' } = {}) {
    const g = new THREE.Group();
    g.name = 'pressure_cutaway';
    const plinth = new THREE.Mesh(new THREE.CylinderGeometry(0.95, 1.05, 0.22, 24), toon('#1e293b'));
    plinth.position.set(0, 0.11, 0);
    const outerGlass = new THREE.Mesh(
      new THREE.CylinderGeometry(0.88, 0.88, 1.55, 24, 1, true),
      new THREE.MeshBasicMaterial({ color: accent, transparent: true, opacity: 0.22, side: THREE.DoubleSide, depthWrite: false })
    );
    outerGlass.position.set(0, 1.05, 0);
    const hullMat = toon('#eab308');
    const hullCore = new THREE.Mesh(new THREE.SphereGeometry(0.42, 20, 16), hullMat);
    hullCore.position.set(0, 1.02, 0);
    const seamRing = new THREE.Mesh(new THREE.TorusGeometry(0.43, 0.045, 8, 22), toon('#334155'));
    seamRing.position.set(0, 1.02, 0);
    const arrows = [];
    const arrMat = new THREE.MeshBasicMaterial({ color: warnColor, toneMapped: false });
    for (let i = 0; i < 6; i++) {
      const ang = (i / 6) * Math.PI * 2;
      const ag = new THREE.Group();
      const shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, 0.34, 8), arrMat);
      shaft.rotation.z = Math.PI / 2;
      const tip = new THREE.Mesh(new THREE.CylinderGeometry(0.0, 0.09, 0.18, 8), arrMat);
      tip.rotation.z = -Math.PI / 2;
      tip.position.x = 0.24;
      ag.add(shaft, tip);
      ag.position.set(Math.cos(ang) * 0.78, 1.02 + Math.sin(ang) * 0.78, 0.18);
      ag.rotation.z = ang + Math.PI;
      g.add(ag);
      arrows.push({ g: ag, ang });
    }
    const hdr = kioskScreen({ width: 1.55, height: 0.36, title: String(title).slice(0, 22), lines: ['PRESSURE: 1,100 ATM', 'HULL STRESS CRITICAL'], accent, tall: 0 });
    hdr.position.set(0, 2.02, 0.18);
    g.add(plinth, outerGlass, hullCore, seamRing, hdr);
    g.group = g;
    g.animate = (t) => {
      const squeeze = 0.16 * (0.5 + 0.5 * Math.sin(t * 4.2));
      hullCore.scale.set(1.0 - squeeze * 0.85, 1.0 + squeeze * 0.35, 1.0 - squeeze * 0.85);
      seamRing.scale.setScalar(1.0 - squeeze * 0.65);
      for (const a of arrows) {
        const rad = 0.86 - squeeze * 0.9;
        a.g.position.set(Math.cos(a.ang) * rad, 1.02 + Math.sin(a.ang) * rad, 0.18);
      }
    };
    return g;
  }

  function seaCreature({ color = '#1e293b', glow = '#22d3ee' } = {}) {
    const g = new THREE.Group();
    g.name = 'sea_creature';
    const bodyMat = toon(color);
    const body = new THREE.Mesh(new THREE.SphereGeometry(0.42, 16, 12), bodyMat);
    body.scale.set(1.35, 1.0, 0.92);
    const tail = new THREE.Mesh(new THREE.ConeGeometry(0.28, 0.62, 10), bodyMat);
    tail.rotation.z = Math.PI / 2;
    tail.position.set(-0.68, 0, 0);
    const lureStem = new THREE.Mesh(new THREE.CylinderGeometry(0.015, 0.02, 0.55, 8), toon('#475569'));
    lureStem.position.set(0.48, 0.42, 0);
    lureStem.rotation.z = -0.58;
    const lureOrb = new THREE.Mesh(new THREE.SphereGeometry(0.09, 10, 10), new THREE.MeshBasicMaterial({ color: glow, toneMapped: false }));
    lureOrb.position.set(0.72, 0.62, 0);
    const lureLight = new THREE.PointLight(glow, 1.6, 4.5, 1.5);
    lureLight.position.copy(lureOrb.position);
    const eyeMat = new THREE.MeshBasicMaterial({ color: '#facc15', toneMapped: false });
    for (const sz of [0.22, -0.22]) {
      const eye = new THREE.Mesh(new THREE.SphereGeometry(0.065, 8, 8), eyeMat);
      eye.position.set(0.32, 0.14, sz);
      g.add(eye);
    }
    g.add(body, tail, lureStem, lureOrb, lureLight);
    g.group = g;
    g.animate = (t) => {
      tail.rotation.y = Math.sin(t * 5.4) * 0.35;
      g.position.y += Math.sin(t * 1.9) * 0.002;
      lureLight.intensity = 1.3 + 0.5 * Math.sin(t * 4.2);
    };
    return g;
  }

  function midAirSplash({ mugColor = '#f8fafc', liquidColor = '#6f4e37', glowColor = '#38bdf8' } = {}) {
    const g = new THREE.Group();
    g.name = 'mid_air_splash';
    const ceramic = toon(mugColor);
    const mug = new THREE.Group();
    const cup = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.09, 0.21, 18), ceramic);
    cup.castShadow = true;
    const handle = new THREE.Mesh(new THREE.TorusGeometry(0.062, 0.017, 8, 16, Math.PI), ceramic);
    handle.position.set(0.105, 0.0, 0);
    handle.rotation.z = -Math.PI / 2;
    mug.add(cup, handle);
    mug.position.set(0, 1.36, 0);
    mug.rotation.set(0.18, 0.2, -0.78);
    g.add(mug);

    const coffeeMat = toon(liquidColor);
    const curve = new THREE.QuadraticBezierCurve3(
      new THREE.Vector3(0.08, 1.30, 0.0),
      new THREE.Vector3(0.24, 1.15, 0.04),
      new THREE.Vector3(0.32, 0.88, 0.06)
    );
    const stream = new THREE.Mesh(new THREE.TubeGeometry(curve, 16, 0.032, 10, false), coffeeMat);
    stream.castShadow = true;
    g.add(stream);
    for (const [dx, dy, dz, r] of [
      [0.18, 1.24, 0.05, 0.038], [0.27, 1.10, -0.04, 0.042], [0.35, 0.96, 0.08, 0.036],
      [0.29, 0.80, -0.02, 0.030], [0.38, 0.68, 0.04, 0.028], [0.15, 1.44, -0.06, 0.024],
      [0.42, 0.86, -0.05, 0.026], [0.22, 0.62, 0.03, 0.022],
    ]) {
      const drop = new THREE.Mesh(new THREE.SphereGeometry(r, 12, 10), coffeeMat);
      drop.position.set(dx, dy, dz);
      drop.castShadow = true;
      g.add(drop);
    }
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(0.38, 0.014, 8, 36),
      new THREE.MeshBasicMaterial({ color: glowColor, transparent: true, opacity: 0.75, toneMapped: false })
    );
    ring.rotation.x = Math.PI / 2;
    ring.position.set(0.18, 1.12, 0);
    g.add(ring);
    g.group = g;
    g.animate = (t) => { ring.scale.setScalar(1.0 + 0.04 * Math.sin(t * 2.5)); };
    return g;
  }

  function photonField({ count = 24, color = '#fde047', accent = '#38bdf8' } = {}) {
    const g = new THREE.Group();
    g.name = 'photon_field';
    const orbs = [];
    for (let i = 0; i < count; i++) {
      const col = i % 3 === 0 ? accent : color;
      const mat = new THREE.MeshBasicMaterial({ color: col, toneMapped: false });
      const orb = new THREE.Mesh(new THREE.SphereGeometry(i % 4 === 0 ? 0.075 : 0.052, 14, 12), mat);
      const px = ((i * 73) % 100) / 100 * 3.4 - 1.7;
      const py = 0.55 + ((i * 41) % 100) / 100 * 1.45;
      const pz = ((i * 29) % 100) / 100 * 1.8 - 0.9;
      orb.position.set(px, py, pz);
      const streak = new THREE.Mesh(
        new THREE.CylinderGeometry(0.010, 0.024, 0.34, 8),
        new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.45, toneMapped: false })
      );
      streak.rotation.z = Math.PI / 2;
      streak.position.set(px - 0.18, py, pz);
      g.add(orb, streak);
      orbs.push({ orb, streak, x0: px });
    }
    g.group = g;
    g.animate = (t, activeX = null) => {
      for (let i = 0; i < orbs.length; i++) {
        const { orb, streak, x0 } = orbs[i];
        const near = activeX == null ? 1.0 : Math.max(0.22, 1.0 - Math.abs(x0 - activeX) * 0.55);
        orb.material.opacity = near;
        orb.scale.setScalar(0.85 + 0.35 * near);
        streak.material.opacity = 0.25 + 0.45 * near;
      }
    };
    return g;
  }

  function moleculeCloud({ count = 16, color = '#38bdf8', bondColor = '#e0f2fe' } = {}) {
    const g = new THREE.Group();
    g.name = 'molecule_cloud';
    const atomMat = new THREE.MeshPhysicalMaterial({ color, roughness: 0.22, clearcoat: 0.85, emissive: color, emissiveIntensity: 0.28 });
    const bondMat = toon(bondColor);
    const items = [];
    for (let i = 0; i < count; i++) {
      const mol = new THREE.Group();
      const a1 = new THREE.Mesh(new THREE.SphereGeometry(0.072, 14, 12), atomMat);
      a1.position.x = -0.055;
      const a2 = new THREE.Mesh(new THREE.SphereGeometry(0.072, 14, 12), atomMat);
      a2.position.x = 0.055;
      const bridge = new THREE.Mesh(new THREE.CylinderGeometry(0.022, 0.022, 0.11, 8), bondMat);
      bridge.rotation.z = Math.PI / 2;
      mol.add(a1, a2, bridge);
      mol.position.set(((i * 61) % 100) / 100 * 2.2 - 1.1, 0.55 + ((i * 37) % 100) / 100 * 1.35, ((i * 19) % 100) / 100 * 0.9 - 0.45);
      mol.rotation.set((i * 0.7) % 3.14, (i * 1.1) % 3.14, 0.3);
      g.add(mol);
      items.push(mol);
    }
    g.group = g;
    g.animate = (t, frozen = true) => {
      if (frozen) return;
      for (let i = 0; i < items.length; i++) items[i].rotation.y += 0.015;
    };
    return g;
  }

  return {
    midAirSplash,
    photonField,
    moleculeCloud,
    trafficSignal,
    mechanismCutaway,
    pressureCutaway,
    submersible,
    seaCreature,
    sedan,
    truck,
    cottage,
    fountain,
    signBoard,
    windowPane,
    wristwatch,
    bird,
    flock,
    fromParts,
    newsBoard,
    fence,
    crate,
    weldingTorch,
    coffeeMug,
    wrenchTool,
    tire,
    streetShop,
    pineTree,
    streetLamp,
    loadNormalizedGlb,
    glbModel,
    autoStoryGlbs,
    layeredWindowCutaway,
    flowParticles,
    forceArrows,
    makeWheel,
    desk,
    chair,
    sofa,
    laptop,
    gamingRig,
    wallClock,
    brainHolo,
    shoppingCart,
    dualClocks,
    hospitalBed,
    airplane,
    mallShowcase,
    escalator,
    checkInCounter,
    luggageCart,
    shelfAisle,
    gameWorldVfx,
    kioskScreen,
    parkingMeter,
    extrudeBox,
    quiverMesh,
    quiver: quiverMesh,
    partFx,
  };
}
