// SCULPT3D (kit hero prop + physical FX adapter over templates/pieces/fx/*)
// Provides curved beveled ExtrudeGeometry / LatheGeometry / TubeGeometry prop builders + frame-accurate
// quiver / highlight / impact recoil synced to templates/pieces/fxmath without duplicating any kit FX logic.
import { lightBand, markGlow, strongBlink } from '/pieces/fx/highlight_part.js';
import { timetable, thingAt, boardShake, countIn } from '/pieces/fx/fly_and_hit.js';

export const partFx = { lightBand, markGlow, strongBlink, timetable, thingAt, boardShake, countIn };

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

    return { group: wg, valveHolder, chalkMesh, tire };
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
    // Lathe tapered post
    const lPts = [new THREE.Vector2(0.18, 0), new THREE.Vector2(0.16, 0.06), new THREE.Vector2(0.055, 0.14), new THREE.Vector2(0.045, tall), new THREE.Vector2(0, tall)];
    const post = new THREE.Mesh(new THREE.LatheGeometry(lPts, 18), standMat);
    post.castShadow = true;
    g.add(post);

    const frame = extrudeBox(width + 0.10, height + 0.10, 0.09, 0.04, bezelMat, 0.02);
    frame.position.set(0, tall - height * 0.5, 0);
    g.add(frame);

    const cv = document.createElement('canvas');
    cv.width = 512; cv.height = 320;
    const c2 = cv.getContext('2d');
    const tex = new THREE.CanvasTexture(cv);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 4;

    const redraw = (tStr, rows, acc = accent) => {
      c2.fillStyle = '#08121f';
      c2.fillRect(0, 0, 512, 320);
      c2.fillStyle = acc;
      c2.fillRect(0, 0, 512, 56);
      c2.fillStyle = '#ffffff';
      c2.font = 'bold 28px monospace';
      c2.fillText(String(tStr || '').slice(0, 26), 18, 38);
      c2.font = 'bold 22px monospace';
      (rows || []).slice(0, 5).forEach((ln, idx) => {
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
    screenMesh.position.set(0, tall, 0.049);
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
    if (!obj) return;
    const d = f - hitFrame;
    if (d < 0 || d > frames) return;
    const decay = Math.exp(-d / 4.2);
    obj.rotation.z = 0.045 * amp * decay * Math.sin(d * 2.1);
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
    for (const wx of [-1.42, 0.42, 1.32]) {
      for (const sz of [-1, 1]) {
        const w = makeWheel(wheelRadius, 0.24, { withChalk: false });
        w.group.position.set(wx, wheelRadius, sz * wAX);
        g.add(w.group);
      }
    }
    g.group = g;
    g.quiverAt = (f, hitFrame, amp = 1.0) => quiverMesh(g, f, hitFrame, amp);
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

  return {
    sedan,
    truck,
    bird,
    newsBoard,
    fence,
    crate,
    makeWheel,
    desk,
    kioskScreen,
    parkingMeter,
    extrudeBox,
    quiverMesh,
    quiver: quiverMesh,
    partFx,
  };
}
