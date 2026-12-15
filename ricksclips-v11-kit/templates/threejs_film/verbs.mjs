// Universal Story-Driven 3D Physics Verbs Engine for RicksClips Three.js Films.
// Purely deterministic by frame index (safe for out-of-order / parallel Puppeteer frame rendering).

function hash01(n) {
  let x = (n | 0) ^ 0x9e3779b9;
  x = Math.imul(x ^ (x >>> 16), 0x85ebca6b);
  x = Math.imul(x ^ (x >>> 13), 0xc2b2ae35);
  return ((x ^ (x >>> 16)) >>> 0) / 4294967295;
}

const clamp01 = v => (v < 0 ? 0 : v > 1 ? 1 : v);
const easeOutCubic = u => 1 - Math.pow(1 - u, 3);
const easeInOut = u => (u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2);

function toThree(THREE, B2T, pl, ref) {
  if (!ref) return null;
  if (Array.isArray(ref) && ref.length >= 2) {
    return B2T([ref[0], ref[1], ref[2] ?? 0]);
  }
  if (typeof ref === 'string') {
    if (pl.anchors && pl.anchors[ref]) {
      const a = typeof pl.anchors[ref] === 'function' ? pl.anchors[ref](0) : pl.anchors[ref];
      if (Array.isArray(a)) return B2T(a);
    }
    const obj = findSceneObject(pl.scene, ref);
    if (obj) {
      const v = new THREE.Vector3();
      obj.getWorldPosition(v);
      return v;
    }
  }
  return null;
}

const STATIC_ARCH_NAMES = new Set(['ground', 'zoneground', 'floor', 'floorplanks', 'ceilingslab', 'wallback', 'wallleft', 'wallright', 'sky']);

function findSceneObject(scene, name) {
  if (!scene || !name) return null;
  const target = String(name).toLowerCase().replace(/[^a-z0-9]/g, '');
  if (!target || STATIC_ARCH_NAMES.has(target)) return null;
  const exact = scene.getObjectByName(name);
  if (exact) return exact;
  let found = null;
  scene.traverse(o => {
    if (found || o.userData?.isVerbFx) return;
    const cand = String(o.name || o.userData?.tag || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    if (cand && !STATIC_ARCH_NAMES.has(cand) && (cand === target || cand.includes(target) || (cand.length >= 4 && target.includes(cand)))) {
      found = o;
    }
  });
  return found;
}

function resolveFrameWindow(v, fr, endFrame) {
  const f0 = v.at != null ? fr(v.at) : (v.f0 != null ? fr(v.f0) : 0);
  const f1 = v.until != null ? fr(v.until) : (v.f1 != null ? fr(v.f1) : Math.min(endFrame - 1, f0 + 75));
  return [f0, Math.max(f0 + 1, f1)];
}

const FX_PRESETS = {
  sparks: { color: '#ffdf4d', emissive: '#ff6a00', count: 16, spread: 1.5, speedY: 2.1, grav: -9.5, size: 0.04, life: 0.45, additive: true, alpha: 0.92 },
  steam:  { color: '#f8fafc', emissive: '#cbd5e1', count: 8,  spread: 0.18, speedY: 0.85, grav: 0.18, size: 0.042, life: 1.05, additive: false, alpha: 0.42 },
  smoke:  { color: '#64748b', emissive: '#334155', count: 10, spread: 0.42, speedY: 1.35, grav: 0.15, size: 0.12, life: 1.10, additive: false, alpha: 0.62 },
  dust:   { color: '#d6c3a5', emissive: '#a89274', count: 12, spread: 0.85, speedY: 0.75, grav: -0.6, size: 0.11, life: 0.70, additive: false, alpha: 0.58 },
  snow:   { color: '#ffffff', emissive: '#bae6fd', count: 14, spread: 0.90, speedY: 0.55, grav: -3.4, size: 0.045, life: 0.75, additive: false, alpha: 0.85 },
  water:  { color: '#38bdf8', emissive: '#0284c7', count: 14, spread: 1.15, speedY: 2.10, grav: -9.8, size: 0.05, life: 0.55, additive: false, alpha: 0.78 },
};

export function createVerbEngine(THREE, { B2T, fr }) {
  const sceneCaches = new WeakMap();

  function getPlaceCache(pl) {
    let cache = sceneCaches.get(pl.scene);
    if (!cache) {
      const fxGroup = new THREE.Group();
      fxGroup.name = '__verb_fx_group';
      fxGroup.userData.isVerbFx = true;
      fxGroup.userData.noExport = true;
      pl.scene.add(fxGroup);
      cache = {
        fxGroup,
        baseState: new WeakMap(),
        pool: [],
        rings: [],
      };
      sceneCaches.set(pl.scene, cache);
    }
    return cache;
  }

  function snapshotBase(cache, obj) {
    if (!obj || cache.baseState.has(obj)) return cache.baseState.get(obj);
    const snap = {
      pos: obj.position.clone(),
      rot: obj.rotation.clone(),
      scale: obj.scale.clone(),
      visible: obj.visible,
    };
    cache.baseState.set(obj, snap);
    return snap;
  }

  function ensureParticle(cache, idx, fxType) {
    const p = FX_PRESETS[fxType] || FX_PRESETS.sparks;
    while (cache.pool.length <= idx) {
      const geo = new THREE.SphereGeometry(1, 6, 6);
      const mat = new THREE.MeshBasicMaterial({
        color: p.color,
        transparent: true,
        opacity: 0.9,
        depthWrite: !p.additive,
      });
      const m = new THREE.Mesh(geo, mat);
      m.visible = false;
      m.userData.isVerbFx = true;
      m.userData.noExport = true;
      cache.fxGroup.add(m);
      cache.pool.push(m);
    }
    const mesh = cache.pool[idx];
    mesh.material.color.set(p.color);
    mesh.material.blending = p.additive ? THREE.AdditiveBlending : THREE.NormalBlending;
    mesh.material.depthWrite = !p.additive;
    return mesh;
  }

  function ensureRing(cache, idx, colorHex) {
    while (cache.rings.length <= idx) {
      const geo = new THREE.RingGeometry(0.28, 0.38, 28);
      geo.rotateX(-Math.PI / 2);
      const mat = new THREE.MeshBasicMaterial({
        color: colorHex || '#facc15',
        transparent: true,
        opacity: 0.85,
        side: THREE.DoubleSide,
        depthWrite: false,
      });
      const m = new THREE.Mesh(geo, mat);
      m.visible = false;
      m.userData.isVerbFx = true;
      m.userData.noExport = true;
      cache.fxGroup.add(m);
      cache.rings.push(m);
    }
    const ring = cache.rings[idx];
    ring.material.color.set(colorHex || '#facc15');
    return ring;
  }

  function apply(R, pl, f, t) {
    const verbs = Array.isArray(R.film?.verbs) ? R.film.verbs : [];
    const cache = getPlaceCache(pl);

    // Reset all previously animated props & FX pool deterministically on every frame render
    for (const m of cache.pool) m.visible = false;
    for (const r of cache.rings) r.visible = false;
    pl.scene.traverse(o => {
      if (cache.baseState.has(o)) {
        const s = cache.baseState.get(o);
        o.position.copy(s.pos);
        o.rotation.copy(s.rot);
        o.scale.copy(s.scale);
        o.visible = s.visible;
      }
    });

    if (!verbs.length) return;

    let poolCursor = 0;
    let ringCursor = 0;
    const placeName = R.cam[f]?.place;

    for (let vi = 0; vi < verbs.length; vi++) {
      const v = verbs[vi];
      if (v.place && placeName && v.place !== placeName) continue;
      const [f0, f1] = resolveFrameWindow(v, fr, R.end);
      const u = clamp01((f - f0) / (f1 - f0));
      const active = f >= f0 && f <= f1;
      const kind = String(v.kind || '').toLowerCase();

      // 1. MOVE ALONG PATH (cars, trucks, planes, falling props, doors/crates)
      if (kind === 'move_along_path') {
        const obj = findSceneObject(pl.scene, v.obj);
        if (!obj) continue;
        const base = snapshotBase(cache, obj);
        const pFrom = toThree(THREE, B2T, pl, v.from) || base.pos.clone();
        const pTo = toThree(THREE, B2T, pl, v.to) || base.pos.clone().add(new THREE.Vector3(v.dx ?? 4, v.dz ?? 0, -(v.dy ?? 0)));
        const eu = v.ease === 'linear' ? u : easeInOut(u);
        const holdU = f < f0 ? 0 : f > f1 ? 1 : eu;
        const prevU = Math.max(0, holdU - 0.02);
        const posNow = pFrom.clone().lerp(pTo, holdU);
        const posPrev = pFrom.clone().lerp(pTo, prevU);
        if (v.arc_h) posNow.y += Math.sin(holdU * Math.PI) * v.arc_h;
        obj.position.copy(posNow);

        const moveVec = posNow.clone().sub(posPrev);
        if (moveVec.lengthSq() > 1e-6 && v.face_motion === true) {
          obj.rotation.y = Math.atan2(moveVec.x, moveVec.z) + ((v.yaw_offset || 0) * Math.PI) / 180;
        }
        // Subtle suspension brake dip at arrival when stopping
        if (v.brake_dip && holdU > 0.78 && holdU < 0.99) {
          const dip = Math.sin(((holdU - 0.78) / 0.21) * Math.PI);
          obj.rotation.x += dip * 0.06;
        }
        // Spin any child wheel/tire/rotor meshes proportional to travel distance
        const dist = posNow.distanceTo(pFrom);
        obj.traverse(ch => {
          if (ch.isMesh && /wheel|tire|tyre|rotor|blade/i.test(ch.name || '')) {
            ch.rotation.x = dist * 2.4;
          }
        });
      }

      // 2. LAUNCH AND HIT (flying tire, tossed tool, debris + target bounce)
      else if (kind === 'launch_and_hit') {
        const obj = findSceneObject(pl.scene, v.obj);
        if (obj) {
          const base = snapshotBase(cache, obj);
          const pFrom = toThree(THREE, B2T, pl, v.from) || base.pos.clone();
          const pTo = toThree(THREE, B2T, pl, v.target || v.to) || pFrom.clone().add(new THREE.Vector3(3, 0, 0));
          const impactU = v.impact_u ?? 0.78;
          if (f < f0) {
            obj.position.copy(pFrom);
          } else if (u <= impactU) {
            const k = u / impactU;
            const arc = v.arc_h ?? 1.25;
            obj.position.copy(pFrom).lerp(pTo, k);
            obj.position.y += Math.sin(k * Math.PI) * arc;
            obj.rotation.z += k * Math.PI * 3.0;
            obj.rotation.x += k * Math.PI * 1.5;
          } else {
            // Rebound after impact
            const r = (u - impactU) / Math.max(0.01, 1 - impactU);
            const bounce = Math.abs(Math.sin(r * Math.PI * 1.5)) * (1 - r) * 0.55;
            const dir = pTo.clone().sub(pFrom).setY(0).normalize();
            obj.position.copy(pTo).addScaledVector(dir, r * (v.bounce_dist ?? 0.65));
            obj.position.y = Math.max(0.18, pTo.y) + bounce;
            obj.rotation.z += (impactU + r * 0.35) * Math.PI * 3.0;
          }
        }
        // Target actor / victim recoil + brief camera impact tremor right after contact
        const impactF = f0 + Math.round((v.impact_u ?? 0.78) * (f1 - f0));
        const tgtGlass = v.hit_obj && findSceneObject(pl.scene, v.hit_obj);
        if (tgtGlass && typeof tgtGlass.userData?.setCracked === 'function') {
          tgtGlass.userData.setCracked(f >= impactF);
        }
        if (f >= impactF && f <= impactF + 14) {
          const dt = (f - impactF) / 14;
          const kick = Math.sin(dt * Math.PI) * (1 - dt * 0.4);
          const card = v.hit_who && R.cards?.[v.hit_who];
          if (card && card.mesh.visible) {
            card.mesh.rotation.z += kick * 0.24;
            card.mesh.scale.y *= 1 - kick * 0.16;
            card.mesh.scale.x *= 1 + kick * 0.14;
          }
          if (tgtGlass) {
            snapshotBase(cache, tgtGlass);
            tgtGlass.rotation.z += kick * 0.15;
          }
          // Impact glass/spark burst at contact point
          const impactPt = toThree(THREE, B2T, pl, v.target || v.to) || new THREE.Vector3(0.4, 0.9, 0.0);
          for (let bi = 0; bi < 8; bi++) {
            const bm = ensureParticle(cache, poolCursor++, 'sparks');
            const age = (f - impactF) / R.fps;
            const ang = (bi / 8) * Math.PI * 2 + vi;
            bm.visible = true;
            bm.position.set(
              impactPt.x + Math.cos(ang) * 2.1 * age,
              Math.max(0.05, impactPt.y + 1.6 * age - 4.5 * age * age),
              impactPt.z + Math.sin(ang) * 1.4 * age,
            );
            bm.scale.setScalar(0.05 * (1 - dt));
            bm.material.opacity = 0.85 * (1 - dt);
          }
          R.camera.position.x += Math.sin(f * 2.7) * 0.08 * (1 - dt);
          R.camera.position.y += Math.cos(f * 3.4) * 0.06 * (1 - dt);
        }
      }

      // 3. HOLD TOOL (snap scene prop cleanly onto actor fist)
      else if (kind === 'hold_tool' && active) {
        const obj = findSceneObject(pl.scene, v.obj);
        if (!obj) continue;
        snapshotBase(cache, obj);
        let handPos = null;
        if (v.who && typeof window.handWorld === 'function') {
          const hw = window.handWorld(v.who, f);
          const idx = v.hand === 'L' ? 1 : 0;
          if (hw && Array.isArray(hw.hands) && hw.hands[idx]) {
            handPos = B2T(hw.hands[idx]);
          }
        }
        if (!handPos && v.who && R.cards?.[v.who]?.mesh.visible) {
          handPos = R.cards[v.who].mesh.position.clone().add(new THREE.Vector3(0.28, 0.92, 0.15));
        }
        if (handPos) {
          obj.visible = true;
          obj.position.copy(handPos);
          obj.position.z += 0.14;
          obj.position.x += (v.hand === 'L' ? -0.06 : 0.08);
          if (v.offset) obj.position.add(new THREE.Vector3(v.offset[0] || 0, v.offset[1] || 0, v.offset[2] || 0));
          const bob = Math.sin((f - f0) * 0.35) * 0.06;
          obj.rotation.z += bob;
        }
      }

      // 4. EMIT AT TIP (sparks, steam, smoke, dust, snow, water)
      else if (kind === 'emit_at_tip' && active) {
        const fxType = FX_PRESETS[v.fx_kind] ? v.fx_kind : 'sparks';
        const preset = FX_PRESETS[fxType];
        let origin = toThree(THREE, B2T, pl, v.at_pos || v.target);
        if (!origin && v.obj) {
          const obj = findSceneObject(pl.scene, v.obj);
          if (obj) {
            origin = new THREE.Vector3();
            obj.getWorldPosition(origin);
            origin.y += v.tip_y ?? (obj.userData?.tipOffset?.[1] ?? 0.25);
          }
        }
        if (!origin && v.who && typeof window.handWorld === 'function') {
          const hw = window.handWorld(v.who, f);
          if (hw?.hands?.[0]) origin = B2T(hw.hands[0]);
        }
        if (!origin) continue;
        const lifeFrames = Math.max(4, Math.round(preset.life * R.fps));
        for (let pi = 0; pi < preset.count; pi++) {
          const ageF = (f - f0 + pi * 2) % lifeFrames;
          const age = ageF / R.fps;
          const seed = vi * 1009 + Math.floor((f - f0 + pi * 2) / lifeFrames) * 97 + pi * 31;
          const vx = (hash01(seed + 1) - 0.5) * 2 * preset.spread;
          const vz = (hash01(seed + 2) - 0.5) * 2 * preset.spread;
          const vy = preset.speedY * (0.55 + 0.9 * hash01(seed + 3));
          const m = ensureParticle(cache, poolCursor++, fxType);
          m.visible = true;
          m.position.set(
            origin.x + vx * age,
            Math.max(0.03, origin.y + vy * age + 0.5 * preset.grav * age * age),
            origin.z + vz * age,
          );
          const fade = clamp01(1 - ageF / lifeFrames);
          const sc = preset.size * (0.45 + 0.75 * fade);
          m.scale.setScalar(sc);
          m.material.opacity = fade * (preset.alpha ?? 0.90);
        }
      }

      // 5. POINT OR INSPECT (pulsing focus ring on floor / target + actor lean)
      else if (kind === 'point_or_inspect' && active) {
        const tgt = toThree(THREE, B2T, pl, v.target || v.obj);
        if (tgt) {
          const ring = ensureRing(cache, ringCursor++, v.color || '#facc15');
          ring.visible = true;
          const pulse = 1 + 0.18 * Math.sin((f - f0) * 0.35);
          ring.position.set(tgt.x, 0.025, tgt.z);
          ring.scale.setScalar((v.radius ?? 1.0) * pulse);
          ring.material.opacity = 0.55 + 0.35 * Math.abs(Math.sin((f - f0) * 0.2));
        }
        const card = v.who && R.cards?.[v.who];
        if (card && card.mesh.visible && tgt) {
          const dx = tgt.x - card.mesh.position.x;
          card.mesh.rotation.z += Math.max(-0.14, Math.min(0.14, -dx * 0.04));
        }
      }

      // 6. REACT (squash-and-stretch hop / shock quiver anchored on feet)
      else if (kind === 'react' && active) {
        const card = v.who && R.cards?.[v.who];
        if (!card || !card.mesh.visible) continue;
        const r = clamp01((f - f0) / Math.min(18, f1 - f0));
        if (v.style === 'tremble') {
          card.mesh.position.x += Math.sin((f - f0) * 2.2) * 0.05;
        } else {
          const hop = Math.sin(r * Math.PI);
          const sy = 1 + 0.14 * hop - 0.08 * Math.sin(r * Math.PI * 2);
          const sx = 1 / Math.sqrt(Math.max(0.75, sy));
          card.mesh.scale.y *= sy;
          card.mesh.scale.x *= sx;
          card.mesh.position.y += hop * 0.22;
          card.blob.scale.multiplyScalar(Math.max(0.65, 1 - hop * 0.25));
        }
      }

      // 7. INTERCEPT AND LAND (mid-air catch + soft safe touchdown on ground)
      else if (kind === 'intercept_and_land') {
        const catchU = v.catch_u ?? 0.55;
        const targets = Array.isArray(v.falling) ? v.falling : (v.obj ? [v.obj] : []);
        const catchPos = toThree(THREE, B2T, pl, v.catch_at) || new THREE.Vector3(0, 1.35, 0);
        const landPos = toThree(THREE, B2T, pl, v.land_at) || new THREE.Vector3(catchPos.x, 0, catchPos.z);
        const skyHeight = v.sky_height ?? 7.5;

        const heroCard = v.who && R.cards?.[v.who];
        if (heroCard && heroCard.mesh.visible && f >= f0 && f <= f1) {
          const cur = heroCard.mesh.position.clone();
          if (u < catchU) {
            const k = easeInOut(u / catchU);
            heroCard.mesh.position.lerpVectors(cur, new THREE.Vector3(catchPos.x, cur.y, catchPos.z), k);
            heroCard.mesh.position.y += Math.sin(k * Math.PI) * 1.15; // leap up to catch!
          } else {
            const k = easeOutCubic((u - catchU) / Math.max(0.01, 1 - catchU));
            const startY = cur.y + 1.15 * Math.sin(Math.PI * 0.92);
            heroCard.mesh.position.lerpVectors(
              new THREE.Vector3(catchPos.x, startY * 0.35, catchPos.z),
              new THREE.Vector3(landPos.x, 0, landPos.z),
              k,
            );
            heroCard.mesh.position.y = Math.max(0, heroCard.mesh.position.y);
            heroCard.blob.position.set(heroCard.mesh.position.x, 0.012, heroCard.mesh.position.z);
          }
        }

        targets.forEach((id, idx) => {
          const lateral = (idx - (targets.length - 1) / 2) * 0.65;
          let targetPos;
          if (f < f0) {
            targetPos = new THREE.Vector3(catchPos.x + lateral, skyHeight, catchPos.z);
          } else if (u < catchU) {
            const k = u / catchU;
            // Freefall acceleration (k^2)
            targetPos = new THREE.Vector3(
              catchPos.x + lateral * (1 - 0.35 * k),
              skyHeight * (1 - k * k) + catchPos.y * (k * k),
              catchPos.z,
            );
          } else {
            const k = easeOutCubic((u - catchU) / Math.max(0.01, 1 - catchU));
            targetPos = new THREE.Vector3(
              catchPos.x + lateral * (0.65 + 0.45 * k),
              Math.max(0, catchPos.y * (1 - k)),
              catchPos.z + (k * 0.25),
            );
          }
          const card = R.cards?.[id];
          if (card && card.mesh.visible) {
            card.mesh.position.copy(targetPos);
            card.blob.position.set(targetPos.x, 0.012, targetPos.z);
            card.blob.scale.setScalar(Math.max(0.25, 1 - targetPos.y * 0.1) * card.m.headPx * card.k * 0.42);
            if (f >= f0 && u < catchU) card.mesh.rotation.z = Math.sin(u * Math.PI * 5) * 0.22;
          } else {
            const obj = findSceneObject(pl.scene, id);
            if (obj) {
              snapshotBase(cache, obj);
              obj.position.copy(targetPos);
            }
          }
        });
      }
    }
  }

  return { apply };
}
