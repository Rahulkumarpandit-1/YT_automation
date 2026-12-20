// Composable Collision-Free 3D Biome & Zone Templates for RicksClips Three.js Sets.
// Every zone keeps the central actor stage (|x| <= 3.6, y_plan in [-2.4, 2.2]) clear of solid obstacle meshes
// while surrounding it with rich foreground/midground props, signage, lights, and distant skyline depth.

function hash01(n) {
  let x = (n | 0) ^ 0x9e3779b9;
  x = Math.imul(x ^ (x >>> 16), 0x85ebca6b);
  x = Math.imul(x ^ (x >>> 13), 0xc2b2ae35);
  return ((x ^ (x >>> 16)) >>> 0) / 4294967295;
}

export function makeZones3d(THREE, scene, ctx) {
  const { toon, sculpt, pbr, relief, sky } = ctx;

  function addGround(color, size = [46, 46]) {
    const mat = relief ? relief('stone', color, { scale: 2.0 }) : toon(color);
    const m = new THREE.Mesh(new THREE.PlaneGeometry(size[0], size[1]), mat);
    m.rotation.x = -Math.PI / 2;
    m.receiveShadow = true;
    m.name = 'zone_ground';
    scene.add(m);
    return m;
  }

  function addRoadStrip({ zCenter = -0.3, width = 4.6, length = 42, color = '#334155', dashed = '#facc15' } = {}) {
    const g = new THREE.Group();
    const road = new THREE.Mesh(new THREE.BoxGeometry(length, 0.03, width), toon(color));
    road.position.set(0, 0.012, zCenter);
    road.receiveShadow = true;
    g.add(road);
    if (dashed) {
      for (let x = -length * 0.45; x <= length * 0.45; x += 2.2) {
        const dash = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.01, 0.14), toon(dashed));
        dash.position.set(x, 0.03, zCenter);
        g.add(dash);
      }
    }
    scene.add(g);
    return g;
  }

  function addMountainRange({ zBack = -22, yBase = -0.15, spanW = 78, depthD = 22, peakH = 8.0, lowCol = '#6d8d59', highCol = '#47685c', ridgeCol = '#7a9a8c', seed = 7 } = {}) {
    const geo = new THREE.PlaneGeometry(spanW, depthD, 54, 18);
    geo.rotateX(-Math.PI / 2);
    const pos = geo.attributes.position;
    const cols = new Float32Array(pos.count * 3);
    const cLo = new THREE.Color(lowCol);
    const cHi = new THREE.Color(highCol);
    const cRg = new THREE.Color(ridgeCol);
    for (let i = 0; i < pos.count; i++) {
      const x = pos.getX(i);
      const z = pos.getZ(i);
      const envZ = Math.max(0, Math.sin(((z + depthD * 0.5) / depthD) * Math.PI));
      const fbmH =
        Math.sin(x * 0.14 + seed * 1.3) * 0.45 +
        Math.cos(x * 0.31 - z * 0.22 + seed) * 0.28 +
        Math.sin(x * 0.63 + z * 0.41 + seed * 2.1) * 0.14 +
        0.55;
      const h = Math.max(0, envZ * peakH * Math.max(0.12, fbmH));
      pos.setY(i, yBase + h);
      const t = Math.min(1, h / Math.max(1, peakH * 0.92));
      const c = cLo.clone().lerp(t > 0.72 ? cRg : cHi, t);
      cols[i * 3] = c.r;
      cols[i * 3 + 1] = c.g;
      cols[i * 3 + 2] = c.b;
    }
    geo.computeVertexNormals();
    geo.setAttribute('color', new THREE.BufferAttribute(cols, 3));
    const mat = new THREE.MeshLambertMaterial({ vertexColors: true });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.position.set(0, 0, zBack);
    mesh.userData.noExport = true;
    scene.add(mesh);
    return mesh;
  }

  function addEnclosingRoom({ width = 15.0, height = 5.6, depth = 11.5, zBack = -4.6, color = '#e8edf2', trimColor = '#1e293b', ceilColor = '#f8fafc', signText = '', windowView = true } = {}) {
    const g = new THREE.Group();
    const wallMat = toon(color);
    const sideMat = toon(color);

    const back = new THREE.Mesh(new THREE.BoxGeometry(width, height, 0.35), wallMat);
    back.position.set(0, height * 0.5, zBack);
    back.receiveShadow = true;
    g.add(back);

    const wainscot = new THREE.Mesh(new THREE.BoxGeometry(width + 0.05, 1.05, 0.38), toon('#cbd5e1'));
    wainscot.position.set(0, 0.525, zBack + 0.01);
    const rail = new THREE.Mesh(new THREE.BoxGeometry(width + 0.1, 0.10, 0.42), toon(trimColor));
    rail.position.set(0, 1.08, zBack + 0.02);
    g.add(wainscot, rail);

    const wallL = new THREE.Mesh(new THREE.BoxGeometry(0.35, height, depth), sideMat);
    wallL.position.set(-width * 0.5, height * 0.5, zBack + depth * 0.5);
    const wallR = new THREE.Mesh(new THREE.BoxGeometry(0.35, height, depth), sideMat);
    wallR.position.set(width * 0.5, height * 0.5, zBack + depth * 0.5);
    g.add(wallL, wallR);

    const ceil = new THREE.Mesh(new THREE.BoxGeometry(width + 0.4, 0.24, depth + 0.4), toon(ceilColor));
    ceil.position.set(0, height + 0.10, zBack + depth * 0.5);
    ceil.userData.noExport = true;
    g.add(ceil);

    for (const fx of [-2.4, 2.4]) {
      const fixt = new THREE.Mesh(new THREE.BoxGeometry(1.5, 0.08, 0.36), new THREE.MeshBasicMaterial({ color: '#ffffff', toneMapped: false }));
      fixt.position.set(fx, height - 0.05, -2.0);
      fixt.userData.role = 'lamp';
      g.add(fixt);
    }
    const roomFill = new THREE.PointLight('#fff9eb', 1.45, 18, 1.2);
    roomFill.position.set(0, height - 0.55, -1.6);
    g.add(roomFill);

    if (windowView) {
      const winFrame = new THREE.Mesh(new THREE.BoxGeometry(3.4, 2.1, 0.16), toon(trimColor));
      winFrame.position.set(-3.1, height * 0.54, zBack + 0.16);
      const paneTop = new THREE.Mesh(new THREE.PlaneGeometry(3.1, 0.95), new THREE.MeshBasicMaterial({ color: '#93c5fd', toneMapped: false }));
      paneTop.position.set(-3.1, height * 0.54 + 0.46, zBack + 0.25);
      paneTop.userData.role = 'lamp';
      const paneBot = new THREE.Mesh(new THREE.PlaneGeometry(3.1, 0.95), new THREE.MeshBasicMaterial({ color: '#e0f2fe', toneMapped: false }));
      paneBot.position.set(-3.1, height * 0.54 - 0.46, zBack + 0.25);
      const mullV = new THREE.Mesh(new THREE.BoxGeometry(0.08, 1.92, 0.18), toon(trimColor));
      mullV.position.set(-3.1, height * 0.54, zBack + 0.25);
      const mullH = new THREE.Mesh(new THREE.BoxGeometry(3.1, 0.07, 0.18), toon(trimColor));
      mullH.position.set(-3.1, height * 0.54, zBack + 0.25);
      g.add(winFrame, paneTop, paneBot, mullV, mullH);
    }

    if (signText) {
      const cv = document.createElement('canvas');
      cv.width = 512; cv.height = 128;
      const c2 = cv.getContext('2d');
      c2.fillStyle = trimColor; c2.fillRect(0, 0, 512, 128);
      c2.strokeStyle = '#facc15'; c2.lineWidth = 6; c2.strokeRect(6, 6, 500, 116);
      c2.fillStyle = '#f8fafc'; c2.font = 'bold 40px sans-serif'; c2.textAlign = 'center'; c2.textBaseline = 'middle';
      c2.fillText(String(signText).slice(0, 18), 256, 64);
      const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace;
      const bd = new THREE.Mesh(new THREE.PlaneGeometry(3.2, 0.78), new THREE.MeshBasicMaterial({ map: tex, toneMapped: false }));
      bd.position.set(1.6, height * 0.72, zBack + 0.22);
      g.add(bd);
    }
    scene.add(g);
    return g;
  }

  function buildWeather(kind) {
    const k = String(kind || '').toLowerCase();
    if (!['snow', 'rain', 'dust', 'embers'].includes(k)) return () => {};
    const count = k === 'snow' ? 110 : k === 'rain' ? 95 : 55;
    const col = k === 'snow' ? '#ffffff' : k === 'rain' ? '#93c5fd' : k === 'embers' ? '#fb923c' : '#d6c3a5';
    const grp = new THREE.Group();
    grp.userData.noExport = true;
    const mat = new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: k === 'snow' ? 0.85 : 0.65, depthWrite: false });
    const geo = k === 'rain' ? new THREE.BoxGeometry(0.025, 0.34, 0.025) : new THREE.SphereGeometry(k === 'snow' ? 0.055 : 0.045, 6, 6);
    const parts = [];
    for (let i = 0; i < count; i++) {
      const m = new THREE.Mesh(geo, mat);
      grp.add(m);
      parts.push({
        m,
        x0: (hash01(i * 13 + 1) - 0.5) * 14,
        y0: hash01(i * 13 + 2) * 8.0,
        z0: (hash01(i * 13 + 3) - 0.5) * 10 - 1.0,
        spd: k === 'rain' ? 8.5 + hash01(i + 5) * 3 : k === 'snow' ? 1.15 + hash01(i + 5) * 0.65 : 0.7 + hash01(i + 5) * 0.5,
        sway: 0.4 + hash01(i + 9) * 0.6,
        ph: hash01(i + 17) * Math.PI * 2,
      });
    }
    scene.add(grp);
    return (f, t) => {
      for (const p of parts) {
        const span = 8.2;
        if (k === 'embers') {
          const yy = (p.y0 + t * p.spd) % span;
          p.m.position.set(p.x0 + Math.sin(t * 2.1 + p.ph) * 0.35, yy, p.z0);
        } else {
          const yy = span - ((t * p.spd + p.y0) % span);
          p.m.position.set(
            p.x0 + (k === 'snow' ? Math.sin(t * 1.4 + p.ph) * p.sway : 0),
            yy,
            p.z0,
          );
        }
      }
    };
  }

  function build({ zone = 'town_street', weather = 'none', label = '', envSpec = null } = {}) {
    label = String(label || '').replace(/^(?:PLACE|ZONE|ROOM|SCENE)[_\s]+/i, '').trim();
    const rawZ = String(zone || 'town_street').toLowerCase();
    const knownTokens = [
      [/submersible_cockpit|sub_cockpit|submarine_interior|submarine_cabin|research_deck/, 'submersible_cockpit'],
      [/xray_cutaway|xray|cutaway/, 'xray_cutaway'],
      [/deep_ocean|underwater|abyss|mariana|trench|submersible|submarine|ocean_floor|seabed|coral|kelp|bathysphere/, 'deep_ocean'],
      [/space_cosmos|black_hole|supernova|galaxy|nebula|cosmos|astronaut|space_station|asteroid|lunar|mars_surface/, 'space_cosmos'],
      [/aircraft_cabin|cabin/, 'aircraft_cabin'],
      [/workshop|garage|repair|weld/, 'workshop_garage'],
      [/game_world|arcade_world|virtual|cyberspace|into_game|inside_screen/, 'game_world'],
      [/bus_stop|bus\s*stop|transit_stop|waiting_bus/, 'bus_stop'],
      [/shopping_mall|mall|shopping_plaza|dept_store|escalator|boutique/, 'shopping_mall'],
      [/airport|terminal|runway|boarding|airline|flight_gate|check_in/, 'airport_terminal'],
      [/hospital|clinic|medical|ward|emergency_room|doctor_room/, 'hospital_clinic'],
      [/control_room|control_center|power_grid|substation|command_center|server_room|mission_control|grid_control/, 'control_room'],
      [/gaming|gamer|arcade|bedroom|game_room/, 'gaming_bedroom'],
      [/living|waiting|lounge|apartment|sofa/, 'living_room'],
      [/diner|cafe|coffee|restaurant|counter/, 'diner_interior'],
      [/scholar|library|archive|15\d\d|16\d\d|medieval|histor/, 'scholar_study'],
      [/office|desk|study|corp|boardroom|laptop|coding/, 'office_interior'],
      [/police|precinct|jail|court/, 'police_precinct'],
      [/\b(snow|snowy|ice|icy|winter|arctic|mountain|alpine|cold)\b/, 'snow_mountain'],
      [/highway|freeway|expressway/, 'highway_road'],
      [/outback|farm|desert|plains/, 'outback_open'],
      [/market|bazaar|plaza|grocery|supermarket/, 'market_square'],
      [/town|city|street|village|road|avenue|outdoor|neighborhood|suburb/, 'town_street'],
    ];
    let z = 'auto_environment';
    for (const [rx, targetZ] of knownTokens) {
      if (rx.test(rawZ)) { z = targetZ; break; }
    }
    const anchors = {
      hero_spot: [-1.4, 0.0, 0.0],
      partner_spot: [1.5, 0.0, 0.0],
      center_prop: [0.0, 0.5, 0.0],
      back_center: [0.0, -3.4, 0.0],
      road_left: [-4.2, -0.3, 0.0],
      road_right: [4.2, -0.3, 0.0],
    };

    const zoneUpdaters = [];
    if (z === 'game_world') {
      addGround('#4338ca');
      const pathPad = new THREE.Mesh(new THREE.BoxGeometry(10, 0.08, 4.5), toon('#7c3aed'));
      pathPad.position.set(0, 0.04, -0.8);
      scene.add(pathPad);
      const gvfx = sculpt.gameWorldVfx({ count: 16 });
      scene.add(gvfx.group);
      zoneUpdaters.push((f, t) => gvfx.update(t));
      const archRing = new THREE.Mesh(new THREE.TorusGeometry(2.8, 0.16, 12, 32), new THREE.MeshBasicMaterial({ color: '#facc15', toneMapped: false }));
      archRing.position.set(0, 2.2, -4.4);
      scene.add(archRing);
      const portalGlow = new THREE.Mesh(new THREE.CircleGeometry(2.6, 28), new THREE.MeshBasicMaterial({ color: '#38bdf8', transparent: true, opacity: 0.38, toneMapped: false }));
      portalGlow.position.set(0, 2.2, -4.45);
      scene.add(portalGlow);
      for (const [bx, bz, col, lbl] of [[-3.4, -3.8, '#ec4899', 'BONUS!'], [3.4, -3.9, '#22c55e', 'COMBO x5']]) {
        const cr = sculpt.crate({ width: 0.85, height: 0.85, depth: 0.85, label: lbl, color: col });
        cr.position.set(bx, 0, bz);
        scene.add(cr);
      }
      anchors.game_portal = [0.0, 4.4, 1.5];
    } else if (z === 'snow_mountain') {
      addGround('#e2e8f0');
      addRoadStrip({ zCenter: -0.2, width: 4.2, color: '#475569', dashed: '#f8fafc' });
      // Sculpted alpine mountain range (smooth organic ridges instead of sharp cone geometry)
      addMountainRange({ zBack: -24, peakH: 13.5, lowCol: '#94a3b8', highCol: '#f1f5f9', ridgeCol: '#ffffff', seed: 11 });
      addMountainRange({ zBack: -17, peakH: 7.5, lowCol: '#cbd5e1', highCol: '#e2e8f0', ridgeCol: '#f8fafc', seed: 3 });
      // Snowed town buildings + pines outside hero corridor (z <= -4.4)
      for (const [bx, col, roof, txt] of [[-4.8, '#cbd5e1', '#b91c1c', label || 'LODGE'], [4.6, '#e2e8f0', '#0369a1', 'BAKERY']]) {
        const shop = sculpt.streetShop({ width: 3.4, height: 3.4, depth: 2.6, wallColor: col, roofColor: roof, signText: txt, snowCap: true });
        shop.position.set(bx, 0, -4.8);
        scene.add(shop);
      }
      for (const [tx, tz, sc] of [[-7.2, -3.8, 1.15], [-0.4, -5.2, 1.25], [7.2, -3.9, 1.1], [2.4, -5.4, 0.95]]) {
        const tr = sculpt.pineTree({ scale: sc, snowCap: true });
        tr.position.set(tx, 0, tz);
        scene.add(tr);
      }
      for (const lx of [-3.0, 3.0]) {
        const lamp = sculpt.streetLamp({ height: 3.8, snowCap: true });
        lamp.position.set(lx, 0, -3.3);
        scene.add(lamp);
      }
    } else if (z === 'workshop_garage') {
      addGround('#475569');
      addEnclosingRoom({ width: 15, height: 5.6, depth: 11.5, zBack: -4.6, color: '#334155', trimColor: '#0f172a', ceilColor: '#cbd5e1', signText: label || 'GARAGE BAY', windowView: true });
      const bench = sculpt.desk({ width: 2.6, depth: 0.9, height: 0.92, topColor: '#64748b', bodyColor: '#1e293b' });
      bench.position.set(-2.4, 0, -3.6);
      const crt = sculpt.crate({ width: 0.75, height: 0.65, depth: 0.75, label: 'PARTS', color: '#b45309' });
      crt.position.set(3.6, 0, -3.6);
      const scr = sculpt.kioskScreen({ width: 1.45, height: 0.92, title: label || 'DIAGNOSTICS' });
      scr.position.set(2.2, 0.72, -3.7);
      const torch = sculpt.weldingTorch({ bodyColor: '#2563eb' });
      torch.position.set(-1.5, 0.95, -3.5);
      const wrench = sculpt.wrenchTool();
      wrench.position.set(-2.2, 0.95, -3.4);
      wrench.rotation.x = Math.PI / 2;
      scene.add(bench, crt, scr, torch, wrench);
      anchors.workbench = [-2.4, 3.6, 0.95];
    } else if (z === 'diner_interior') {
      addGround('#78350f');
      addEnclosingRoom({ width: 14.5, height: 5.4, depth: 11.0, zBack: -4.5, color: '#b45309', trimColor: '#451a03', ceilColor: '#fef3c7', signText: label || 'DINER CAFE', windowView: true });
      const counter = sculpt.desk({ width: 3.4, depth: 1.0, height: 0.92, topColor: '#fef3c7', bodyColor: '#78350f' });
      counter.position.set(0.4, 0, -3.2);
      const mug = sculpt.coffeeMug({ color: '#f8fafc' });
      mug.position.set(-0.3, 0.93, -3.0);
      scene.add(counter, mug);
      anchors.coffee_mug = [-0.3, 3.0, 0.93];
      anchors.counter = [0.4, 3.2, 0.92];
    } else if (z === 'highway_road') {
      addGround('#8a7750');
      const verge = new THREE.Mesh(new THREE.BoxGeometry(66, 0.025, 22), toon('#64884c'));
      verge.position.set(0, 0.01, -14.2);
      verge.receiveShadow = true;
      addRoadStrip({ zCenter: -0.2, width: 5.4, length: 56, color: '#4c566a', dashed: '#facc15' });
      const railF = sculpt.fence({ length: 28, height: 0.72, panels: 7 });
      railF.position.set(0, 0, -3.7);
      addMountainRange({ zBack: -25, peakH: 10.2, lowCol: '#6b8e58', highCol: '#4c7157', ridgeCol: '#709280', seed: 19 });
      addMountainRange({ zBack: -17, peakH: 5.4, lowCol: '#799c61', highCol: '#5b8153', ridgeCol: '#698d64', seed: 5 });
      const trH = sculpt.pineTree({ scale: 1.05 });
      trH.position.set(-5.8, 0, -6.5);
      const trH2 = sculpt.pineTree({ scale: 0.92 });
      trH2.position.set(6.4, 0, -7.2);
      scene.add(verge, railF, trH, trH2);
    } else if (z === 'scholar_study') {
      addGround('#5c3c22');
      addEnclosingRoom({ width: 14.5, height: 5.4, depth: 11.0, zBack: -4.4, color: '#9a7b56', trimColor: '#3f2a1d', ceilColor: '#e7dec8', signText: label && !/office/i.test(label) ? label : 'ARCHIVE STUDY', windowView: true });
      const oakDesk = sculpt.desk({ width: 2.4, depth: 0.95, height: 0.80, topColor: '#8c5a30', bodyColor: '#4a2e18' });
      oakDesk.position.set(0.2, 0, -3.1);
      const scrollBoard = sculpt.newsBoard({ headline: label && !/office/i.test(label) ? label : 'CHRONICLE', subhead: 'HISTORICAL RECORD', tag: 'ARCHIVE' });
      scrollBoard.position.set(-2.6, 0, -3.5);
      const bookCrate = sculpt.crate({ width: 0.72, height: 0.62, depth: 0.72, label: 'BOOKS', color: '#7c2d12' });
      bookCrate.position.set(2.8, 0, -3.4);
      scene.add(oakDesk, scrollBoard, bookCrate);
      anchors.desk_center = [0.2, 3.1, 0.82];
      anchors.parchment_chart = [-2.6, 3.5, 0.8];
    } else if (z === 'gaming_bedroom') {
      addGround('#5b677a');
      addEnclosingRoom({ width: 14.5, height: 5.4, depth: 11.0, zBack: -4.4, color: '#e2e8f0', trimColor: '#1e293b', ceilColor: '#f8fafc', signText: label || 'GAME ZONE', windowView: true });
      const rig = sculpt.gamingRig({ title: label || 'LEVEL 99', accent: '#ec4899' });
      rig.group.position.set(0.95, 0, -1.62);
      rig.group.rotation.y = -0.35;
      const gmChair = sculpt.chair({ seatColor: '#ef4444' });
      gmChair.group.position.set(0.08, 0, -0.92);
      gmChair.group.rotation.y = 0.25;
      const clk = sculpt.wallClock({ radius: 0.44, hour: 4.0, label: 'CLOCK' });
      clk.group.position.set(-0.35, 2.45, -4.16);
      scene.add(rig.group, gmChair.group, clk.group);
      anchors.gaming_rig = [0.95, 1.62, 0.80];
      anchors.desk_center = [0.95, 1.62, 0.80];
      anchors.chair_seat = [0.08, 0.92, 0.46];
      anchors.wall_clock = [-0.35, 4.16, 2.45];
      zoneUpdaters.push((f, t) => {
        clk.setClockHours(4.0 + Math.min(3.0, t * 0.25));
        if (Math.floor(t * 2) % 2 === 0 || f < 5) rig.redraw(t > 4.0 ? 2 : 1, Math.floor(t * 2));
      });
    } else if (z === 'living_room') {
      addGround('#b48a64');
      addEnclosingRoom({ width: 14.5, height: 5.4, depth: 11.0, zBack: -4.4, color: '#f5efe6', trimColor: '#334155', ceilColor: '#ffffff', signText: label || 'WAITING ROOM', windowView: true });
      const sf = sculpt.sofa({ width: 1.95, color: '#3b82f6' });
      sf.group.position.set(0.25, 0, -1.05);
      const tbl = sculpt.desk({ width: 1.15, depth: 0.65, height: 0.48, color: '#a16207' });
      tbl.group.position.set(-1.35, 0, -1.65);
      const clk = sculpt.wallClock({ radius: 0.44, hour: 4.0, label: 'CLOCK' });
      clk.group.position.set(-0.35, 2.45, -4.16);
      scene.add(sf.group, tbl.group, clk.group);
      anchors.sofa_seat = [0.25, 1.05, 0.44];
      anchors.wall_clock = [-0.35, 4.16, 2.45];
      zoneUpdaters.push((f, t) => clk.setClockHours(4.0 + t * 0.01));
    } else if (z === 'bus_stop') {
      addGround('#64748b');
      addRoadStrip({ zCenter: 0.45, width: 4.2, length: 48, color: '#334155', dashed: '#facc15' });
      const sw = new THREE.Mesh(new THREE.BoxGeometry(42, 0.06, 4.6), toon('#cbd5e1'));
      sw.position.set(0, 0.03, -2.9);
      sw.receiveShadow = true;
      scene.add(sw);
      // Sleek bus stop bench placed BEHIND the seated hip line so seated card never clips backrest
      const benchGrp = new THREE.Group();
      const seatTop = new THREE.Mesh(new THREE.BoxGeometry(1.75, 0.09, 0.46), toon('#d97706'));
      seatTop.position.set(0, 0.44, 0);
      const seatBack = new THREE.Mesh(new THREE.BoxGeometry(1.75, 0.44, 0.08), toon('#92400e'));
      seatBack.position.set(0, 0.72, -0.22);
      const legL = new THREE.Mesh(new THREE.BoxGeometry(0.10, 0.44, 0.42), toon('#334155'));
      legL.position.set(-0.75, 0.22, 0);
      const legR = legL.clone(); legR.position.x = 0.75;
      benchGrp.add(seatTop, seatBack, legL, legR);
      benchGrp.position.set(-0.15, 0.06, -1.12);
      scene.add(benchGrp);
      // Glass-canopy bus shelter + route clock behind bench (z = -2.25)
      const shelter = new THREE.Group();
      const roof = new THREE.Mesh(new THREE.BoxGeometry(3.4, 0.14, 1.5), toon('#1d4ed8'));
      roof.position.set(0, 2.55, -2.35);
      const glassBack = new THREE.Mesh(
        new THREE.BoxGeometry(3.1, 2.1, 0.08),
        new THREE.MeshBasicMaterial({ color: '#93c5fd', transparent: true, opacity: 0.34 })
      );
      glassBack.position.set(0, 1.4, -2.85);
      const postL = new THREE.Mesh(new THREE.BoxGeometry(0.12, 2.55, 0.12), toon('#1e293b'));
      postL.position.set(-1.55, 1.28, -2.82);
      const postR = postL.clone(); postR.position.x = 1.55;
      const signPole = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 2.8, 10), toon('#475569'));
      signPole.position.set(2.05, 1.4, -1.85);
      const busSign = sculpt.kioskScreen({ width: 0.95, height: 0.62, title: label || 'BUS STOP 30s' });
      busSign.position.set(2.05, 2.35, -1.80);
      shelter.add(roof, glassBack, postL, postR, signPole, busSign);
      scene.add(shelter);
      const bClk = sculpt.wallClock({ radius: 0.36, hour: 5.0, label: 'WAIT' });
      bClk.group.position.set(-1.05, 2.10, -2.72);
      scene.add(bClk.group);
      for (const [bx, col, rf, txt] of [[-5.6, '#f1f5f9', '#b45309', 'BAKERY'], [5.4, '#fef3c7', '#0284c7', 'CAFE']]) {
        const b = sculpt.streetShop({ width: 3.4, height: 3.6, depth: 2.4, wallColor: col, roofColor: rf, signText: txt });
        b.position.set(bx, 0.06, -5.2);
        scene.add(b);
      }
      const lamp = sculpt.streetLamp({ height: 4.0 });
      lamp.position.set(2.6, 0.06, -2.6);
      scene.add(lamp);
      anchors.bench_seat = [-0.15, 1.12, 0.50];
      anchors.chair_seat = [-0.15, 1.12, 0.50];
      anchors.bus_sign = [2.05, 1.80, 2.35];
      zoneUpdaters.push((f, t) => bClk.setClockHours(5.0 + t * 0.008));
    } else if (z === 'office_interior') {
      const cleanWallLbl = (!label || /^(?:OFFICE(?:\s*INTERI?O?R?)?|\s*OFFICE\s*ROOM|PLACE\s*OFFICE)$/i.test(label)) ? 'WORK STUDIO' : label;
      addGround('#8c6239');
      addEnclosingRoom({ width: 14.5, height: 5.4, depth: 11.0, zBack: -4.4, color: '#e2e8f0', trimColor: '#1e293b', ceilColor: '#ffffff', signText: cleanWallLbl, windowView: true });
      const offDesk = sculpt.desk({ width: 2.0, depth: 0.88, height: 0.78, topColor: '#b45309', bodyColor: '#334155' });
      offDesk.position.set(0.95, 0, -1.62);
      offDesk.rotation.y = -0.32;
      const lpt = sculpt.laptop({ title: label || 'CODE.PY', mode: 'code' });
      lpt.group.position.set(0.88, 0.78, -1.52);
      lpt.group.rotation.y = -0.32;
      const ch = sculpt.chair({ seatColor: '#2563eb' });
      ch.group.position.set(0.08, 0, -0.92);
      ch.group.rotation.y = 0.25;
      const mug = sculpt.coffeeMug();
      mug.position.set(1.38, 0.79, -1.45);
      scene.add(offDesk, lpt.group, ch.group, mug);
      anchors.desk_center = [0.95, 1.62, 0.80];
      anchors.laptop = [0.88, 1.52, 0.86];
      anchors.chair_seat = [0.08, 0.92, 0.46];
    } else if (z === 'police_precinct') {
      addGround('#334155');
      addEnclosingRoom({ width: 15.0, height: 5.4, depth: 11.5, zBack: -4.6, color: '#1e3a8a', trimColor: '#0f172a', ceilColor: '#e2e8f0', signText: label || 'PRECINCT', windowView: false });
      const pDesk = sculpt.desk({ width: 2.4, depth: 0.9, height: 0.82, topColor: '#64748b', bodyColor: '#1e293b' });
      pDesk.position.set(0, 0, -3.4);
      const mon = sculpt.kioskScreen({ width: 1.65, height: 1.02, title: 'CCTV FEED' });
      mon.position.set(0, 0.84, -3.45);
      scene.add(mon, pDesk);
    } else if (z === 'outback_open') {
      addGround('#c97a4b');
      const fnc = sculpt.fence({ length: 18, height: 1.0, panels: 6 });
      fnc.position.set(0, 0, -4.2);
      const tr1 = sculpt.pineTree({ scale: 1.1 });
      tr1.position.set(-6.5, 0, -5.0);
      const tr2 = sculpt.pineTree({ scale: 0.95 });
      tr2.position.set(6.8, 0, -5.4);
      addMountainRange({ zBack: -24, peakH: 7.4, lowCol: '#b8764b', highCol: '#995c3f', ridgeCol: '#a87052', seed: 13 });
      scene.add(fnc, tr1, tr2);
    } else if (z === 'control_room') {
      addGround('#475569');
      addEnclosingRoom({ width: 15.5, height: 5.6, depth: 11.5, zBack: -4.6, color: '#e2e8f0', trimColor: '#1e293b', ceilColor: '#f8fafc', signText: label || 'CONTROL CENTER', windowView: false });
      const consoleDesk = sculpt.desk({ width: 3.2, depth: 0.95, height: 0.84, topColor: '#334155', bodyColor: '#0f172a' });
      consoleDesk.position.set(0.35, 0, -2.1);
      const mainMon = sculpt.kioskScreen({ width: 2.35, height: 1.28, title: label || 'GRID STATUS', lines: ['LOAD: 98.4%', 'RELAY: ONLINE'], accent: '#38bdf8' });
      mainMon.position.set(0.35, 1.56, -3.5);
      const sideMon = sculpt.kioskScreen({ width: 1.45, height: 0.95, title: 'TELEMETRY', lines: ['PHASE A/B/C', 'SIGNAL SYNC'], accent: '#22c55e' });
      sideMon.position.set(-2.3, 1.42, -3.45);
      const chCtrl = sculpt.chair({ seatColor: '#2563eb' });
      chCtrl.group.position.set(-0.25, 0, -1.28);
      chCtrl.group.rotation.y = 0.22;
      scene.add(consoleDesk, mainMon, sideMon, chCtrl.group);
      anchors.desk_center = [0.35, 2.1, 0.84];
      anchors.monitor = [0.35, 3.5, 1.56];
      anchors.chair_seat = [-0.25, 1.28, 0.46];
    } else if (z === 'shopping_mall') {
      addGround('#e2e8f0');
      addEnclosingRoom({ width: 17.5, height: 6.4, depth: 12.5, zBack: -5.2, color: '#f8fafc', trimColor: '#1e293b', ceilColor: '#ffffff', signText: label || 'MALL PLAZA', windowView: false });
      const balc = new THREE.Mesh(new THREE.BoxGeometry(17.2, 0.25, 1.2), toon('#cbd5e1'));
      balc.position.set(0, 3.1, -4.6);
      const railGlass = new THREE.Mesh(new THREE.BoxGeometry(17.2, 0.85, 0.08), new THREE.MeshBasicMaterial({ color: '#bae6fd', transparent: true, opacity: 0.42 }));
      railGlass.position.set(0, 3.62, -4.05);
      scene.add(balc, railGlass);
      const storeL = sculpt.streetShop({ width: 3.8, height: 2.8, depth: 1.6, wallColor: '#fce7f3', roofColor: '#db2777', signText: 'FASHION' });
      storeL.position.set(-4.6, 0, -4.6);
      const storeC = sculpt.streetShop({ width: 3.8, height: 2.8, depth: 1.6, wallColor: '#e0f2fe', roofColor: '#0284c7', signText: 'TECH ZONE' });
      storeC.position.set(-0.2, 0, -4.7);
      const esc = sculpt.escalator ? sculpt.escalator({ height: 2.8, length: 3.6 }) : sculpt.crate({ label: 'ESCALATOR' });
      esc.position.set(4.5, 0, -4.2);
      const shw = sculpt.mallShowcase ? sculpt.mallShowcase({ title: '50% SALE', accent: '#ec4899' }) : sculpt.crate({ label: 'SALE' });
      shw.position.set(-2.3, 0, -2.5);
      const shelf = sculpt.shelfAisle ? sculpt.shelfAisle({ width: 2.1, title: 'OFFERS' }) : sculpt.crate({ label: 'DEALS' });
      shelf.position.set(2.3, 0, -2.8);
      const cart = sculpt.shoppingCart ? sculpt.shoppingCart({ filled: true }) : sculpt.crate({ label: 'CART' });
      cart.position.set(1.5, 0, -1.7);
      scene.add(storeL, storeC, esc, shw, shelf, cart);
      anchors.shopping_cart = [1.5, 1.7, 0.5];
      anchors.mall_showcase = [-2.3, 2.5, 1.0];
      zoneUpdaters.push((f, t) => {
        if (esc.animate) esc.animate(t);
        if (shw.animate) shw.animate(t);
      });
    } else if (z === 'airport_terminal') {
      addGround('#cbd5e1');
      // Place enclosing back wall behind the tarmac diorama (zBack = -12.5) with panoramic steel window mullions at z = -5.2 so the parked jet & sky show RIGHT through the glass!
      addEnclosingRoom({ width: 18.0, height: 6.4, depth: 19.5, zBack: -12.5, color: '#7dd3fc', trimColor: '#0f172a', ceilColor: '#f8fafc', signText: label || 'AIRPORT TERMINAL', windowView: false });
      const winLowerWall = new THREE.Mesh(new THREE.BoxGeometry(17.8, 0.95, 0.32), toon('#cbd5e1'));
      winLowerWall.position.set(0, 0.48, -5.2);
      const winHeaderWall = new THREE.Mesh(new THREE.BoxGeometry(17.8, 1.35, 0.32), toon('#e2e8f0'));
      winHeaderWall.position.set(0, 5.15, -5.2);
      for (const mx of [-6.0, -2.0, 2.0, 6.0]) {
        const mul = new THREE.Mesh(new THREE.BoxGeometry(0.16, 4.4, 0.18), toon('#1e293b'));
        mul.position.set(mx, 2.8, -5.18);
        scene.add(mul);
      }
      const winGlass = new THREE.Mesh(
        new THREE.BoxGeometry(17.6, 3.6, 0.06),
        new THREE.MeshBasicMaterial({ color: '#bae6fd', transparent: true, opacity: 0.22 })
      );
      winGlass.position.set(0, 2.75, -5.18);
      const tarmac = new THREE.Mesh(new THREE.PlaneGeometry(24, 9), toon('#475569'));
      tarmac.rotation.x = -Math.PI / 2; tarmac.position.set(0, 0.02, -8.8);
      const plane = sculpt.airplane ? sculpt.airplane({ bodyColor: '#ffffff', stripeColor: '#2563eb', scale: 1.15 }) : sculpt.crate({ label: 'JET' });
      plane.position.set(0.15, 0.03, -7.8);
      const chk = sculpt.checkInCounter ? sculpt.checkInCounter({ title: 'DEPARTURES', accent: '#0ea5e9' }) : sculpt.desk({ width: 2.5 });
      chk.position.set(-2.6, 0, -3.2);
      const cart = sculpt.luggageCart ? sculpt.luggageCart({ scale: 1.0 }) : sculpt.crate({ label: 'BAGS' });
      cart.position.set(2.2, 0, -2.1);
      scene.add(winLowerWall, winHeaderWall, winGlass, tarmac, plane, chk, cart);
      anchors.check_in = [-2.6, 3.2, 0.95];
      anchors.luggage_cart = [2.2, 2.1, 0.6];
      anchors.airplane = [0.15, 7.8, 1.3];
      zoneUpdaters.push((f, t) => {
        plane.position.x = 0.15 + Math.sin(t * 0.35) * 0.45;
      });
    } else if (z === 'hospital_clinic') {
      addGround('#e2e8f0');
      addEnclosingRoom({ width: 15.0, height: 5.5, depth: 11.2, zBack: -4.5, color: '#f8fafc', trimColor: '#0284c7', ceilColor: '#ffffff', signText: label || 'CARE CLINIC', windowView: true });
      const bed = sculpt.hospitalBed ? sculpt.hospitalBed({ blanketColor: '#38bdf8' }) : sculpt.desk({ width: 1.8 });
      bed.position.set(-1.9, 0, -2.6);
      const dsk = sculpt.desk({ width: 1.8, depth: 0.85, height: 0.78, topColor: '#ffffff', bodyColor: '#0284c7' });
      dsk.position.set(2.0, 0, -2.8);
      scene.add(bed, dsk);
      anchors.hospital_bed = [-1.9, 2.6, 0.65];
    } else if (z === 'aircraft_cabin') {
      // Curved pressurized passenger cabin interior + oval sky windows + passenger seats
      addGround('#1e3a5f');
      const hullMat = toon('#f1f5f9');
      const trimMat = toon('#334155');
      // Cabin side wall & curved ceiling rib arches
      const cabinBack = new THREE.Mesh(new THREE.BoxGeometry(11.5, 4.4, 0.35), hullMat);
      cabinBack.position.set(0, 2.2, -3.6);
      const ceilArch = new THREE.Mesh(new THREE.CylinderGeometry(4.6, 4.6, 12.0, 24, 1, true, 0, Math.PI), toon('#e2e8f0'));
      ceilArch.rotation.z = Math.PI / 2;
      ceilArch.rotation.y = Math.PI / 2;
      ceilArch.position.set(0, 2.4, -1.6);
      const aisleStrip = new THREE.Mesh(new THREE.BoxGeometry(1.5, 0.03, 10.5), toon('#2563eb'));
      aisleStrip.position.set(0, 0.015, -1.5);
      scene.add(cabinBack, ceilArch, aisleStrip);
      // 3 glowing oval airplane windows on rear cabin bulkhead looking out at blue sky & clouds
      for (const wx of [-2.4, 0.0, 2.4]) {
        const bez = new THREE.Mesh(new THREE.CylinderGeometry(0.46, 0.46, 0.14, 24), trimMat);
        bez.rotation.x = Math.PI / 2;
        bez.scale.set(0.86, 1.0, 1.25);
        bez.position.set(wx, 1.95, -3.40);
        const skyPane = new THREE.Mesh(new THREE.CircleGeometry(0.39, 24), new THREE.MeshBasicMaterial({ color: '#7dd3fc', toneMapped: false }));
        skyPane.scale.set(0.84, 1.22, 1);
        skyPane.position.set(wx, 1.95, -3.31);
        const cloudDot = new THREE.Mesh(new THREE.CircleGeometry(0.13, 12), new THREE.MeshBasicMaterial({ color: '#ffffff', toneMapped: false }));
        cloudDot.position.set(wx + 0.08, 1.88, -3.29);
        const pinRing = new THREE.Mesh(new THREE.RingGeometry(0.018, 0.032, 16), new THREE.MeshBasicMaterial({ color: '#fbbf24', toneMapped: false }));
        pinRing.position.set(wx, 1.66, -3.28);
        scene.add(bez, skyPane, cloudDot, pinRing);
      }
      // Two neat side cabin seats clear of central actor stage
      for (const sx of [-1.45, 1.45]) {
        const seat = sculpt.chair({ seatColor: '#1d4ed8' });
        seat.group.position.set(sx, 0, -2.1);
        scene.add(seat.group);
      }
      anchors.airplane_window = [0.0, 3.35, 1.85];
      anchors.cabin_seat_left = [-1.45, 2.1, 0.46];
      anchors.cabin_seat_right = [1.45, 2.1, 0.46];
    } else if (z === 'xray_cutaway') {
      // Isolated slate-navy mechanism explainer studio (no trees, bricks, or unrelated rooms!)
      const dome = new THREE.Mesh(
        new THREE.CylinderGeometry(11.0, 11.0, 9.0, 32, 1, true),
        new THREE.MeshBasicMaterial({ color: '#0f1d38', side: THREE.BackSide })
      );
      dome.position.set(0, 3.5, 0);
      const studioFloor = new THREE.Mesh(new THREE.CircleGeometry(11.0, 36).rotateX(-Math.PI / 2), toon('#16284a'));
      studioFloor.receiveShadow = true;
      const stageDisc = new THREE.Mesh(new THREE.CylinderGeometry(1.75, 1.9, 0.08, 36), toon('#264273'));
      stageDisc.position.set(0, 0.04, -1.8);
      const rimRing = new THREE.Mesh(new THREE.RingGeometry(1.76, 1.88, 36).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: '#38bdf8', toneMapped: false }));
      rimRing.position.set(0, 0.085, -1.8);
      scene.add(dome, studioFloor, stageDisc, rimRing);
      anchors.cutaway_stage = [0.0, 1.8, 0.08];
    } else if (z === 'submersible_cockpit') {
      // Pressurized deep-sea submersible interior: curved bulkhead steel walls + panoramic porthole
      // looking out at glowing abyssal blue ocean & bubbles + pilot chair & sonar telemetry console.
      const subBg = new THREE.Mesh(new THREE.PlaneGeometry(24, 14), new THREE.MeshBasicMaterial({ color: '#03254c', toneMapped: false }));
      subBg.position.set(0, 3.0, -9.5);
      subBg.userData.noExport = true;
      scene.add(subBg);
      addGround('#334155');
      // Pressurized wall frames with centered panoramic open viewport
      const wallL = new THREE.Mesh(new THREE.BoxGeometry(5.6, 5.8, 0.36), toon('#1e293b'));
      wallL.position.set(-4.6, 2.9, -4.5);
      const wallR = new THREE.Mesh(new THREE.BoxGeometry(5.6, 5.8, 0.36), toon('#1e293b'));
      wallR.position.set(4.6, 2.9, -4.5);
      const wallBot = new THREE.Mesh(new THREE.BoxGeometry(4.0, 1.35, 0.36), toon('#334155'));
      wallBot.position.set(0, 0.675, -4.5);
      const wallTop = new THREE.Mesh(new THREE.BoxGeometry(4.0, 1.35, 0.36), toon('#334155'));
      wallTop.position.set(0, 5.125, -4.5);
      const ceil = new THREE.Mesh(new THREE.BoxGeometry(15.5, 0.24, 11.0), toon('#1e293b'));
      ceil.position.set(0, 5.8, -0.2);
      const sideL = new THREE.Mesh(new THREE.BoxGeometry(0.35, 5.8, 11.0), toon('#273444'));
      sideL.position.set(-7.2, 2.9, 0.0);
      const sideR = new THREE.Mesh(new THREE.BoxGeometry(0.35, 5.8, 11.0), toon('#273444'));
      sideR.position.set(7.2, 2.9, 0.0);
      const portRing = new THREE.Mesh(new THREE.TorusGeometry(1.78, 0.14, 12, 32), pbr.metal('steel'));
      portRing.position.set(0, 2.95, -4.35);
      const portGlass = new THREE.Mesh(
        new THREE.CircleGeometry(1.72, 32),
        new THREE.MeshBasicMaterial({ color: '#38bdf8', transparent: true, opacity: 0.26, depthWrite: false, toneMapped: false })
      );
      portGlass.position.set(0, 2.95, -4.42);
      // Animated deep-sea creature & bubbles visible OUTSIDE the glass porthole (z = -6.8)
      const extFish = sculpt.seaCreature ? sculpt.seaCreature({ color: '#0f172a', glow: '#22d3ee' }) : null;
      if (extFish) {
        extFish.group.position.set(-1.1, 2.75, -6.9);
        extFish.group.scale.setScalar(0.85);
        scene.add(extFish.group);
      }
      const conDesk = sculpt.desk({ width: 2.35, depth: 0.78, height: 0.76, topColor: '#334155', bodyColor: '#0f172a' });
      conDesk.position.set(1.05, 0, -1.95);
      const sonarK = sculpt.kioskScreen({ width: 1.55, height: 0.92, title: label || 'DEPTH SONAR', lines: ['DEPTH: 4,200 M', 'EXT PRESSURE: HIGH'], accent: '#38bdf8' });
      sonarK.position.set(1.15, 1.38, -2.25);
      const pilotChair = sculpt.chair({ seatColor: '#2563eb' });
      pilotChair.group.position.set(0.08, 0, -1.05);
      pilotChair.group.rotation.y = 0.22;
      const domeLight = new THREE.PointLight('#bae6fd', 2.8, 16, 1.0);
      domeLight.position.set(0.0, 4.2, -0.5);
      const portGlow = new THREE.PointLight('#38bdf8', 2.2, 12, 1.2);
      portGlow.position.set(0.0, 2.8, -3.5);
      scene.add(wallL, wallR, wallBot, wallTop, ceil, sideL, sideR, portRing, portGlass, conDesk, sonarK, pilotChair.group, domeLight, portGlow);
      anchors.desk_center = [1.05, 1.95, 0.76];
      anchors.sonar_screen = [1.15, 2.25, 1.38];
      anchors.chair_seat = [0.08, 1.05, 0.46];
      zoneUpdaters.push((f, t) => {
        if (extFish) {
          extFish.group.position.x = Math.sin(t * 0.45) * 1.4;
          if (extFish.animate) extFish.animate(t);
        }
      });
    } else if (z === 'deep_ocean') {
      // Abyssal underwater trench biome: deep cyan-to-navy water dome, sculpted seabed ridges,
      // hydrothermal black-smoker vents, volumetric light shafts, glowing marine snow & submersible beam.
      const es = envSpec && typeof envSpec === 'object' ? envSpec : {};
      const deepColor = es.deepColor || '#020b1c';
      const topColor = es.topColor || '#0b4f7a';
      const domeGeo = new THREE.SphereGeometry(56, 32, 20);
      const dPos = domeGeo.attributes.position;
      const dCols = new Float32Array(dPos.count * 3);
      const cBot = new THREE.Color(deepColor);
      const cMid = new THREE.Color('#072c4d');
      const cTop = new THREE.Color(topColor);
      for (let i = 0; i < dPos.count; i++) {
        const yNorm = Math.max(0, Math.min(1, (dPos.getY(i) + 12) / 68));
        const col = yNorm < 0.45 ? cBot.clone().lerp(cMid, yNorm / 0.45) : cMid.clone().lerp(cTop, (yNorm - 0.45) / 0.55);
        dCols[i * 3] = col.r; dCols[i * 3 + 1] = col.g; dCols[i * 3 + 2] = col.b;
      }
      domeGeo.setAttribute('color', new THREE.BufferAttribute(dCols, 3));
      const domeMat = new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.BackSide, fog: false });
      const oceanDome = new THREE.Mesh(domeGeo, domeMat);
      oceanDome.userData.noExport = true;
      scene.add(oceanDome);
      scene.fog = new THREE.Fog('#05203b', 9, 44);

      // Textured ocean seabed terrain with subtle canyon trough in center
      const seaGeo = new THREE.PlaneGeometry(54, 54, 48, 48);
      seaGeo.rotateX(-Math.PI / 2);
      const sPos = seaGeo.attributes.position;
      for (let i = 0; i < sPos.count; i++) {
        const sx = sPos.getX(i);
        const sz = sPos.getZ(i);
        const ridge = Math.sin(sx * 0.28) * 0.25 + Math.cos(sz * 0.24) * 0.22;
        const rim = Math.max(0, (Math.abs(sx) - 3.6) * 0.28);
        sPos.setY(i, Math.max(-0.25, ridge * 0.4 + rim * 0.45));
      }
      seaGeo.computeVertexNormals();
      const seabed = new THREE.Mesh(seaGeo, toon(es.floorColor || '#1e3547'));
      seabed.receiveShadow = true;
      seabed.name = 'ocean_seabed';
      scene.add(seabed);

      addMountainRange({ zBack: -19, yBase: -0.2, spanW: 72, depthD: 20, peakH: 9.2, lowCol: '#0f2942', highCol: '#081b2e', ridgeCol: '#164e63', seed: 19 });

      // Volumetric sun-shaft rays filtering from upper water surface
      for (const [rx, rz, rotZ] of [[-2.4, -5.2, 0.16], [0.4, -6.5, 0.11], [3.2, -5.8, 0.14]]) {
        const rayMat = new THREE.MeshBasicMaterial({ color: '#38bdf8', transparent: true, opacity: 0.14, depthWrite: false, side: THREE.DoubleSide, toneMapped: false });
        const ray = new THREE.Mesh(new THREE.CylinderGeometry(0.45, 2.2, 18.0, 14, 1, true), rayMat);
        ray.position.set(rx, 8.6, rz);
        ray.rotation.z = rotZ;
        ray.userData.noExport = true;
        scene.add(ray);
      }

      // Hydrothermal vents & bioluminescent rock clusters along canyon edges (clear of center corridor)
      const vents = [];
      for (const [vx, vz, vh, vcol] of [[-3.1, -3.5, 2.2, '#f97316'], [3.3, -4.1, 2.7, '#fb923c'], [-4.5, -6.2, 3.1, '#22d3ee']]) {
        const vg = new THREE.Group();
        const chimney = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.72, vh, 10), toon('#273444'));
        chimney.position.y = vh * 0.5;
        chimney.castShadow = true;
        const glowRim = new THREE.Mesh(new THREE.TorusGeometry(0.26, 0.08, 8, 16), new THREE.MeshBasicMaterial({ color: vcol, toneMapped: false }));
        glowRim.rotation.x = Math.PI / 2;
        glowRim.position.y = vh;
        const glowPt = new THREE.PointLight(vcol, 1.8, 7, 1.4);
        glowPt.position.set(0, vh + 0.35, 0);
        vg.add(chimney, glowRim, glowPt);
        vg.position.set(vx, 0, vz);
        scene.add(vg);
        vents.push({ x: vx, y: vh, z: vz, col: vcol, light: glowPt });
      }
      anchors.hydrothermal_vent = [-3.1, 3.5, 1.8];
      anchors.abyss_floor = [0.0, 2.0, 0.0];

      // Ambient underwater lighting so hero submersibles / creatures read crisply without murky darkness
      const waterKey = new THREE.DirectionalLight('#67e8f9', 1.45);
      waterKey.position.set(-4, 14, 6);
      scene.add(waterKey);
      const waterHemi = new THREE.HemisphereLight('#38bdf8', '#082f49', 1.15);
      scene.add(waterHemi);

      // Rising bubbles & glowing marine snow particles
      const bubGrp = new THREE.Group();
      bubGrp.userData.noExport = true;
      const bubs = [];
      for (let i = 0; i < 65; i++) {
        const isBio = i % 4 === 0;
        const bm = new THREE.Mesh(
          new THREE.SphereGeometry(isBio ? 0.038 : 0.028 + hash01(i) * 0.03, 7, 7),
          new THREE.MeshBasicMaterial({ color: isBio ? '#22d3ee' : '#bae6fd', transparent: true, opacity: isBio ? 0.82 : 0.52, toneMapped: false }),
        );
        const bx = (hash01(i * 11 + 1) - 0.5) * 11.5;
        const by = hash01(i * 11 + 2) * 7.5;
        const bz = (hash01(i * 11 + 3) - 0.5) * 9.0 - 1.5;
        bm.position.set(bx, by, bz);
        bubGrp.add(bm);
        bubs.push({ m: bm, x0: bx, y0: by, z0: bz, spd: 0.35 + hash01(i + 19) * 0.75, ph: hash01(i + 23) * 6.28 });
      }
      scene.add(bubGrp);
      zoneUpdaters.push((f, t) => {
        for (const b of bubs) {
          const yy = (b.y0 + t * b.spd) % 7.8;
          b.m.position.set(b.x0 + Math.sin(t * 1.5 + b.ph) * 0.18, yy, b.z0);
        }
        for (const v of vents) {
          v.light.intensity = 1.5 + 0.5 * Math.sin(t * 3.1 + v.x);
        }
      });
    } else if (z === 'space_cosmos') {
      // Cosmic / orbital environment: star dome, glowing nebula backdrop, cratered horizon
      const dome = new THREE.Mesh(new THREE.SphereGeometry(58, 28, 18), new THREE.MeshBasicMaterial({ color: '#040714', side: THREE.BackSide, fog: false }));
      dome.userData.noExport = true;
      scene.add(dome);
      addGround('#334155');
      addMountainRange({ zBack: -21, yBase: -0.2, spanW: 72, depthD: 20, peakH: 6.5, lowCol: '#1e293b', highCol: '#475569', ridgeCol: '#94a3b8', seed: 31 });
      const stars = [];
      const starGrp = new THREE.Group();
      starGrp.userData.noExport = true;
      for (let i = 0; i < 140; i++) {
        const sm = new THREE.Mesh(new THREE.SphereGeometry(0.06 + hash01(i) * 0.08, 6, 6), new THREE.MeshBasicMaterial({ color: i % 5 === 0 ? '#93c5fd' : '#f8fafc', toneMapped: false }));
        const th = hash01(i * 7 + 1) * Math.PI * 2;
        const ph = hash01(i * 7 + 2) * Math.PI * 0.45 + 0.15;
        const r = 36 + hash01(i * 7 + 3) * 8;
        sm.position.set(Math.cos(th) * Math.cos(ph) * r, Math.sin(ph) * r + 2, Math.sin(th) * Math.cos(ph) * r - 6);
        starGrp.add(sm);
        stars.push({ m: sm, ph: hash01(i + 3) * 6.28 });
      }
      scene.add(starGrp);
      const planet = new THREE.Mesh(new THREE.SphereGeometry(4.2, 24, 18), toon('#38bdf8'));
      planet.position.set(-7.5, 9.2, -24);
      const ring = new THREE.Mesh(new THREE.TorusGeometry(6.4, 0.25, 8, 40), new THREE.MeshBasicMaterial({ color: '#bae6fd', transparent: true, opacity: 0.65 }));
      ring.rotation.set(1.22, 0.25, 0.15);
      ring.position.copy(planet.position);
      scene.add(planet, ring);
      zoneUpdaters.push((f, t) => {
        planet.rotation.y = t * 0.06;
        for (const s of stars) {
          s.m.scale.setScalar(0.8 + 0.35 * Math.sin(t * 2.2 + s.ph));
        }
      });
    } else if (z === 'auto_environment') {
      const es = envSpec && typeof envSpec === 'object' ? envSpec : {};
      const isIndoor = es.indoor != null ? Boolean(es.indoor) : /(museum|gym|bank|bakery|cinema|theater|hotel|restaurant|salon|classroom|school|library|temple|lab|hall|studio|room|interior|inside|store|shop|subway|metro|station)/i.test(rawZ);
      const cleanLbl = label || rawZ.replace(/_/g, ' ').toUpperCase().slice(0, 16) || 'SCENE STAGE';
      if (isIndoor) {
        addGround(es.floorColor || '#cbd5e1');
        addEnclosingRoom({ width: 16.0, height: 5.8, depth: 11.5, zBack: -4.6, color: es.wallColor || '#f1f5f9', trimColor: es.trimColor || '#1e293b', ceilColor: '#ffffff', signText: cleanLbl, windowView: true });
        if (sculpt.desk) {
          const dsk = sculpt.desk({ width: 1.85, depth: 0.85, height: 0.78, topColor: '#b45309', bodyColor: es.trimColor || '#334155' });
          dsk.position.set(1.25, 0, -2.15);
          scene.add(dsk);
          anchors.desk_center = [1.25, 2.15, 0.80];
        }
        if (sculpt.kioskScreen) {
          const info = sculpt.kioskScreen({ width: 1.45, height: 0.92, title: cleanLbl, lines: ['LIVE MONITOR', 'ACTIVE'], accent: es.accentColor || '#0ea5e9' });
          info.position.set(-2.1, 1.45, -3.45);
          scene.add(info);
        }
      } else {
        // Universal natural / organic open terrain instead of dumping suburban street shops on arbitrary stories
        addGround(es.floorColor || '#475569');
        addMountainRange({
          zBack: -21,
          yBase: -0.15,
          spanW: 76,
          depthD: 22,
          peakH: 7.4,
          lowCol: es.terrainLow || '#334155',
          highCol: es.terrainHigh || '#1e293b',
          ridgeCol: es.accentColor || '#475569',
          seed: 11,
        });
      }
      if (Array.isArray(es.customParts) && es.customParts.length && sculpt.fromParts) {
        const autoProp = sculpt.fromParts(es.customParts, { name: 'auto_env_prop' });
        autoProp.group.position.set(1.8, 0, -2.5);
        scene.add(autoProp.group);
        zoneUpdaters.push((f, t) => autoProp.animate && autoProp.animate(t));
      }
    } else if (z === 'market_square') {
      addGround('#94a3b8');
      for (const [bx, col, roof, txt] of [[-4.2, '#fef3c7', '#ea580c', label || 'MARKET'], [0.0, '#e0f2fe', '#0284c7', 'STALL'], [4.2, '#fce7f3', '#db2777', 'SWEETS']]) {
        const stall = sculpt.streetShop({ width: 3.1, height: 3.3, depth: 2.4, wallColor: col, roofColor: roof, signText: txt });
        stall.position.set(bx, 0, -4.8);
        scene.add(stall);
      }
      const crateA = sculpt.crate({ width: 0.65, height: 0.55, depth: 0.65, label: 'FRESH' });
      crateA.position.set(-3.8, 0, -2.9);
      scene.add(crateA);
    } else {
      // town_street default: multi-house residential/village street cluster so town shots never look sparse
      const cleanLabel = /^(STREET DAY|VILLAGE DAY|TOWN DAY|PLACE A|PLACE B|SCENE)$/i.test(String(label || '').trim())
        ? ''
        : String(label || '').trim();
      const isHistVillage = /1[3-8]\d\d|village|plague|strasbo|medieval|historic|ancient|town hall|archive/i.test(String(rawZ + ' ' + label));
      addGround(isHistVillage ? '#8b8378' : '#7d8a72');
      if (isHistVillage) {
        addRoadStrip({ zCenter: -0.2, width: 4.4, color: '#78716c', dashed: null });
      } else {
        addRoadStrip({ zCenter: -0.2, width: 4.4, color: '#4c566a', dashed: '#facc15' });
      }
      const sw = new THREE.Mesh(new THREE.BoxGeometry(42, 0.08, 4.4), toon('#dfd6c7'));
      sw.position.set(0, 0.04, -4.5);
      sw.receiveShadow = true;
      scene.add(sw);
      const rowBack = [
        [-8.8, '#efe7d6', '#b45309', 'BAKERY'],
        [-4.5, '#f1f5f9', '#2563eb', cleanLabel || 'TOWN HALL'],
        [0.0, '#fef3c7', '#dc2626', 'MARKET'],
        [4.5, '#fce7f3', '#16a34a', 'INN'],
        [8.8, '#dbeafe', '#9333ea', 'TAILOR'],
      ];
      for (const [bx, col, roof, txt] of rowBack) {
        const bldg = isHistVillage && sculpt.cottage
          ? sculpt.cottage({ width: 3.4, height: 3.1, depth: 2.6, wallColor: col, roofColor: roof, signText: txt })
          : sculpt.streetShop({ width: 3.4, height: 3.8, depth: 2.5, wallColor: col, roofColor: roof, signText: txt });
        bldg.position.set(bx, 0.08, -5.2);
        scene.add(bldg);
      }
      // Second background depth row of houses + distant misty green hills & roadside trees
      for (const [hx, col, roof] of [[-6.8, '#f5efe6', '#9a3412'], [-2.2, '#e2e8f0', '#1d4ed8'], [2.4, '#fef3c7', '#15803d'], [7.0, '#f1f5f9', '#b91c1c']]) {
        const bgHouse = sculpt.cottage
          ? sculpt.cottage({ width: 3.2, height: 3.4, depth: 2.5, wallColor: col, roofColor: roof })
          : sculpt.streetShop({ width: 3.2, height: 3.6, depth: 2.4, wallColor: col, roofColor: roof, signText: 'HOUSE' });
        bgHouse.position.set(hx, 0.08, -9.2);
        scene.add(bgHouse);
      }
      addMountainRange({ zBack: -25, peakH: 7.8, lowCol: '#739169', highCol: '#58785b', ridgeCol: '#6e8c77', seed: 9 });
      for (const [tx, tz, sc] of [[-6.6, -4.0, 0.95], [6.6, -4.1, 0.92]]) {
        const tr = sculpt.pineTree({ scale: sc });
        tr.position.set(tx, 0.08, tz);
        scene.add(tr);
      }
      for (const lx of [-4.0, 0.0, 4.0]) {
        const lamp = sculpt.streetLamp({ height: 3.9 });
        lamp.position.set(lx, 0.08, -3.2);
        scene.add(lamp);
      }
    }

    const isOutdoorZone = z === 'auto_environment'
      ? !(envSpec && envSpec.indoor != null ? Boolean(envSpec.indoor) : /(museum|gym|bank|bakery|cinema|theater|hotel|restaurant|salon|classroom|school|library|temple|lab|hall|studio|room|interior|inside|store|shop|subway|metro|station|cabin|cutaway|xray)/i.test(rawZ))
      : !['workshop_garage', 'diner_interior', 'scholar_study', 'office_interior', 'police_precinct', 'gaming_bedroom', 'living_room', 'shopping_mall', 'airport_terminal', 'hospital_clinic', 'aircraft_cabin', 'xray_cutaway', 'control_room'].includes(z);
    if (isOutdoorZone && sky && sky.on && !scene.getObjectByName('kit_clouds')) {
      const sk = (ctx.place && ctx.place.sky_kind) || 'clear-day';
      sky.clouds({ kind: sk, sunDir: [0.22, 0.28, -0.92], seed: 7 });
    }

    const effectiveWeather = (weather && weather !== 'auto' && weather !== 'none')
      ? weather
      : (z === 'snow_mountain' ? 'snow' : 'none');
    const updateWeather = buildWeather(effectiveWeather);

    return {
      zone: z,
      anchors,
      update: (f, t) => {
        updateWeather(f, t);
        for (const fn of zoneUpdaters) fn(f, t);
      },
    };
  }

  return { build };
}
