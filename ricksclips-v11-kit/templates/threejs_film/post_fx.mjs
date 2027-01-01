// PRO VISUAL STACK for CreatorOS Three.js Film Player (Three.js r165).
// Exports:
//   createProPostFX(THREE, renderer, scene, camera, width, height, opts)
//   makeFresnelXrayMaterial(THREE, opts)
//   patchSkinSSS(THREE, material, opts)
//   loadStudioHDRI(THREE, renderer, url, opts)
//   measureNDCBounds(THREE, object, camera, opts)
//
// Addon imports live in ./vendor/post/ (official Three.js r165 examples/jsm with
// imports rewritten to '../three.module.js' and './<Shader>.js').

import { EffectComposer } from './vendor/post/EffectComposer.js';
import { RenderPass } from './vendor/post/RenderPass.js';
import { UnrealBloomPass } from './vendor/post/UnrealBloomPass.js';
import { BokehPass } from './vendor/post/BokehPass.js';
import { OutputPass } from './vendor/post/OutputPass.js';
import { RGBELoader } from './vendor/post/RGBELoader.js';

function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

/**
 * Sets up an HDR HalfFloat EffectComposer pipeline:
 *   RenderPass -> UnrealBloomPass (subtle, selective) -> optional BokehPass (DOF) -> OutputPass (ACESFilmic safe)
 *
 * OutputPass reads renderer.toneMapping / toneMappingExposure / outputColorSpace and applies
 * tone mapping + sRGB transfer exactly once when presenting to screen.
 */
export function createProPostFX(THREE, renderer, scene, camera, width, height, opts = {}) {
  const size = new THREE.Vector2();
  renderer.getSize(size);
  const w = Math.max(1, Math.round(width ?? size.x ?? 540));
  const h = Math.max(1, Math.round(height ?? size.y ?? 960));
  const pr = renderer.getPixelRatio ? renderer.getPixelRatio() : 1;

  // Preserve caller's ACESFilmic / tone mapping settings; default to ACESFilmic if unset.
  if (opts.toneMapping !== undefined) {
    renderer.toneMapping = opts.toneMapping;
  } else if (opts.ensureACES !== false && renderer.toneMapping === THREE.NoToneMapping) {
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
  }
  if (opts.exposure !== undefined) {
    renderer.toneMappingExposure = opts.exposure;
  }
  if (opts.outputColorSpace !== undefined) {
    renderer.outputColorSpace = opts.outputColorSpace;
  } else if (renderer.outputColorSpace !== THREE.SRGBColorSpace) {
    renderer.outputColorSpace = THREE.SRGBColorSpace;
  }

  const rtOptions = {
    type: THREE.HalfFloatType,
    minFilter: THREE.LinearFilter,
    magFilter: THREE.LinearFilter,
  };
  if (typeof opts.samples === 'number' && opts.samples > 0) {
    rtOptions.samples = opts.samples;
  }

  const renderTarget = new THREE.WebGLRenderTarget(
    Math.max(1, Math.round(w * pr)),
    Math.max(1, Math.round(h * pr)),
    rtOptions
  );
  renderTarget.texture.name = 'CreatorOS.ProPostFX.rt';

  const composer = new EffectComposer(renderer, renderTarget);
  composer.setPixelRatio(pr);
  composer.setSize(w, h);

  const renderPass = new RenderPass(scene, camera);
  composer.addPass(renderPass);

  // Subtle selective bloom defaults: threshold 0.85, strength 0.28 (within 0.22-0.38 range).
  const bloomCfg = opts.bloom && typeof opts.bloom === 'object' ? opts.bloom : {};
  const bloomEnabled = opts.bloom === false ? false : (bloomCfg.enabled ?? true);
  const bloomStrength = clamp(bloomCfg.strength ?? opts.bloomStrength ?? 0.28, 0, 3);
  const bloomRadius = clamp(bloomCfg.radius ?? opts.bloomRadius ?? 0.35, 0, 2);
  const bloomThreshold = clamp(bloomCfg.threshold ?? opts.bloomThreshold ?? 0.85, 0, 10);

  const bloomPass = new UnrealBloomPass(new THREE.Vector2(w, h), bloomStrength, bloomRadius, bloomThreshold);
  bloomPass.enabled = bloomEnabled && bloomStrength > 0;
  composer.addPass(bloomPass);

  // Optional BokehPass (DOF) — created immediately if requested in opts, or lazily via setDOF().
  let bokehPass = null;
  const ensureBokehPass = (focus = 3.0, aperture = 0.0005, maxblur = 0.006) => {
    if (bokehPass) return bokehPass;
    bokehPass = new BokehPass(scene, camera, { focus, aperture, maxblur });
    // Insert right before OutputPass so DOF runs in linear HDR space before tone mapping.
    const outputIdx = Math.max(1, composer.passes.length - 1);
    composer.insertPass(bokehPass, outputIdx);
    const curPr = renderer.getPixelRatio ? renderer.getPixelRatio() : 1;
    bokehPass.setSize(Math.max(1, Math.round(composer._width * curPr)), Math.max(1, Math.round(composer._height * curPr)));
    return bokehPass;
  };

  const outputPass = new OutputPass();
  composer.addPass(outputPass);

  const dofRaw = opts.dof ?? opts.bokeh;
  if (dofRaw) {
    const dCfg = typeof dofRaw === 'object' ? dofRaw : {};
    const dEnabled = dCfg.enabled !== false;
    const focus = dCfg.focus ?? 3.0;
    const aperture = dCfg.aperture ?? 0.0005;
    const maxblur = dCfg.maxblur ?? 0.006;
    const bp = ensureBokehPass(focus, aperture, maxblur);
    bp.enabled = dEnabled && aperture > 0 && maxblur > 0;
  }

  function setBloom(strength, threshold, radius) {
    if (typeof strength === 'number' && Number.isFinite(strength)) {
      bloomPass.strength = clamp(strength, 0, 3);
    }
    if (typeof threshold === 'number' && Number.isFinite(threshold)) {
      bloomPass.threshold = clamp(threshold, 0, 10);
    }
    if (typeof radius === 'number' && Number.isFinite(radius)) {
      bloomPass.radius = clamp(radius, 0, 2);
    }
    bloomPass.enabled = bloomPass.strength > 0;
  }

  function setDOF(focus, aperture, maxblur, enabled = true) {
    const active = enabled !== false &&
      typeof aperture === 'number' && aperture > 0 &&
      typeof maxblur === 'number' && maxblur > 0;
    if (!active) {
      if (bokehPass) bokehPass.enabled = false;
      return;
    }
    const f = typeof focus === 'number' && Number.isFinite(focus) ? Math.max(0.05, focus) : 3.0;
    const bp = ensureBokehPass(f, aperture, maxblur);
    bp.uniforms.focus.value = f;
    bp.uniforms.aperture.value = aperture;
    bp.uniforms.maxblur.value = maxblur;
    if (camera && Number.isFinite(camera.aspect) && camera.aspect > 0) {
      bp.uniforms.aspect.value = camera.aspect;
    }
    bp.enabled = true;
  }

  function setSize(newW, newH) {
    const nw = Math.max(1, Math.round(newW));
    const nh = Math.max(1, Math.round(newH));
    const curPr = renderer.getPixelRatio ? renderer.getPixelRatio() : 1;
    composer.setPixelRatio(curPr);
    composer.setSize(nw, nh);
  }

  function render() {
    renderPass.scene = scene;
    renderPass.camera = camera;
    if (bokehPass && bokehPass.enabled) {
      bokehPass.scene = scene;
      bokehPass.camera = camera;
      if (camera && Number.isFinite(camera.aspect) && camera.aspect > 0) {
        bokehPass.uniforms.aspect.value = camera.aspect;
      }
    }
    composer.render();
  }

  function dispose() {
    if (renderPass.dispose) renderPass.dispose();
    if (bloomPass.dispose) bloomPass.dispose();
    if (bokehPass && bokehPass.dispose) bokehPass.dispose();
    if (outputPass.dispose) outputPass.dispose();
    composer.dispose();
  }

  return {
    composer,
    renderPass,
    bloomPass,
    get bokehPass() { return bokehPass; },
    outputPass,
    setBloom,
    setDOF,
    setSize,
    render,
    dispose,
  };
}

/**
 * Translucent Fresnel holographic glass-skin shader.
 * Renders a crisp cyan edge rim with a nearly invisible core and depthWrite: false
 * so internal anatomy (bones, organs, tendons, wiring) reads cleanly without muddy opacity.
 */
export function makeFresnelXrayMaterial(THREE, opts = {}) {
  const rimColor = new THREE.Color(opts.color ?? '#22eeff');
  const rimBoostColor = new THREE.Color(opts.rimBoostColor ?? '#b4fbff');
  const coreColor = new THREE.Color(opts.coreColor ?? '#031a2b');

  const uniforms = {
    uRimColor: { value: rimColor },
    uRimBoostColor: { value: rimBoostColor },
    uCoreColor: { value: coreColor },
    uPower: { value: Math.max(0.25, opts.power ?? 2.6) },
    uIntensity: { value: Math.max(0.0, opts.intensity ?? 1.55) },
    uCoreOpacity: { value: clamp(opts.coreOpacity ?? 0.04, 0, 1) },
    uEdgeOpacity: { value: clamp(opts.edgeOpacity ?? 0.88, 0, 1) },
    uOpacity: { value: clamp(opts.opacity ?? 1.0, 0, 1) },
    uScanlineFreq: { value: Math.max(1.0, opts.scanlineFreq ?? 60.0) },
    uScanlineStrength: { value: clamp(opts.scanlineStrength ?? 0.05, 0, 0.5) },
    uTime: { value: opts.time ?? 0.0 },
  };

  const vertexShader = /* glsl */`
    varying vec3 vViewNormal;
    varying vec3 vViewPosition;
    varying vec3 vWorldPos;

    void main() {
      vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
      vec4 worldPosition = modelMatrix * vec4(position, 1.0);
      vViewPosition = -mvPosition.xyz;
      vViewNormal = normalMatrix * normal;
      vWorldPos = worldPosition.xyz;
      gl_Position = projectionMatrix * mvPosition;
    }
  `;

  const fragmentShader = /* glsl */`
    uniform vec3 uRimColor;
    uniform vec3 uRimBoostColor;
    uniform vec3 uCoreColor;
    uniform float uPower;
    uniform float uIntensity;
    uniform float uCoreOpacity;
    uniform float uEdgeOpacity;
    uniform float uOpacity;
    uniform float uScanlineFreq;
    uniform float uScanlineStrength;
    uniform float uTime;

    varying vec3 vViewNormal;
    varying vec3 vViewPosition;
    varying vec3 vWorldPos;

    void main() {
      float nLen = length(vViewNormal);
      float vLen = length(vViewPosition);
      vec3 N = nLen > 1e-6 ? vViewNormal / nLen : vec3(0.0, 0.0, 1.0);
      vec3 V = vLen > 1e-6 ? vViewPosition / vLen : vec3(0.0, 0.0, 1.0);

      // abs() handles FrontSide and DoubleSide without inverted rims.
      float ndv = clamp(abs(dot(N, V)), 0.0, 1.0);
      float oneMinus = max(1.0 - ndv, 0.0001);
      float fresnel = pow(oneMinus, max(uPower, 0.001));
      float innerRim = pow(oneMinus, max(uPower * 2.1, 0.001));

      // Subtle holographic scanline shimmer (0 disables cleanly).
      float scan = 1.0;
      if (uScanlineStrength > 0.0001) {
        float wave = 0.5 + 0.5 * sin(vWorldPos.y * uScanlineFreq - uTime * 3.0);
        scan = 1.0 - uScanlineStrength + uScanlineStrength * smoothstep(0.35, 0.9, wave);
      }

      vec3 rimCol = mix(uRimColor, uRimBoostColor, clamp(innerRim * 0.85, 0.0, 1.0));
      vec3 col = mix(uCoreColor * 0.4, rimCol * uIntensity, fresnel) * scan;
      float alpha = clamp(mix(uCoreOpacity, uEdgeOpacity, fresnel) * uOpacity * scan, 0.0, 1.0);

      gl_FragColor = vec4(col, alpha);
    }
  `;

  const mat = new THREE.ShaderMaterial({
    name: 'CreatorOS.FresnelXrayMaterial',
    uniforms,
    vertexShader,
    fragmentShader,
    transparent: true,
    depthWrite: false,
    side: opts.side ?? THREE.FrontSide,
    blending: opts.additive ? THREE.AdditiveBlending : (opts.blending ?? THREE.NormalBlending),
    toneMapped: opts.toneMapped ?? true,
  });

  mat.userData.xrayUniforms = uniforms;
  mat.userData.setTime = (t) => { uniforms.uTime.value = Number.isFinite(t) ? t : 0; };
  mat.userData.setOpacity = (o) => { uniforms.uOpacity.value = clamp(o, 0, 1); };
  mat.userData.setColor = (hex) => { uniforms.uRimColor.value.set(hex); };
  return mat;
}

/**
 * Lightweight wrap-diffuse + warm subsurface rim-bleed via onBeforeCompile.
 * Targets MeshStandardMaterial / MeshPhysicalMaterial (Three.js r165).
 * Includes safe fallback if material is already patched, unsupported, or lacks the shader anchor.
 */
export function patchSkinSSS(THREE, material, opts = {}) {
  if (!material || typeof material !== 'object') return material;

  const sssColor = new THREE.Color(opts.color ?? '#ff5a36');
  const wrap = clamp(opts.wrap ?? 0.45, 0.05, 1.0);
  const strength = Math.max(0.0, opts.strength ?? 0.42);
  const rimStrength = Math.max(0.0, opts.rimStrength ?? 0.55);
  const rimPower = Math.max(0.25, opts.rimPower ?? 2.4);

  if (material.userData && material.userData.__sssPatched) {
    const u = material.userData.__sssUniforms;
    if (u) {
      u.uSssColor.value.copy(sssColor);
      u.uSssWrap.value = wrap;
      u.uSssStrength.value = strength;
      u.uSssRimStrength.value = rimStrength;
      u.uSssRimPower.value = rimPower;
    }
    return material;
  }

  // Only patch built-in lit materials whose fragment shader exposes lights_fragment_end.
  const isPBR = !!(material.isMeshStandardMaterial || material.isMeshPhysicalMaterial);
  const isClassicLit = !!(material.isMeshPhongMaterial || material.isMeshLambertMaterial || material.isMeshToonMaterial);
  if (!isPBR && !isClassicLit) {
    material.userData = material.userData || {};
    material.userData.__sssFallback = 'unsupported_material';
    return material;
  }

  const sssUniforms = {
    uSssColor: { value: sssColor },
    uSssWrap: { value: wrap },
    uSssStrength: { value: strength },
    uSssRimStrength: { value: rimStrength },
    uSssRimPower: { value: rimPower },
  };

  const prevOnBeforeCompile = typeof material.onBeforeCompile === 'function'
    ? material.onBeforeCompile
    : null;
  const prevCacheKey = typeof material.customProgramCacheKey === 'function'
    ? material.customProgramCacheKey.bind(material)
    : null;

  const cacheTag = `creatoros_skin_sss_r165_${isPBR ? 'pbr' : 'classic'}`;

  material.userData = material.userData || {};
  material.userData.__sssUniforms = sssUniforms;
  material.userData.__sssPatched = true;
  material.userData.__sssFallback = false;

  // WebGL2 fallback guard: if compiling on an already-bound / custom shader lacking anchors,
  // skip injection cleanly instead of throwing a GLSL compile error.
  material.customProgramCacheKey = () => {
    const base = prevCacheKey ? prevCacheKey() : '';
    return base ? `${base}|${cacheTag}` : cacheTag;
  };

  material.onBeforeCompile = (shader, renderer) => {
    if (prevOnBeforeCompile) {
      prevOnBeforeCompile(shader, renderer);
    }

    const frag = shader.fragmentShader || '';
    if (!frag.includes('#include <common>') || !frag.includes('#include <lights_fragment_end>')) {
      material.userData.__sssFallback = 'missing_shader_anchor';
      return;
    }

    Object.assign(shader.uniforms, sssUniforms);

    const decl = /* glsl */`
#include <common>
uniform vec3 uSssColor;
uniform float uSssWrap;
uniform float uSssStrength;
uniform float uSssRimStrength;
uniform float uSssRimPower;
`;

    const diffuseExpr = isPBR ? 'material.diffuseColor' : 'diffuseColor.rgb';
    const hasViewDir = frag.includes('geometryViewDir') || isPBR || isClassicLit;
    const viewDirExpr = hasViewDir ? 'geometryViewDir' : 'vec3(0.0, 0.0, 1.0)';
    const normalExpr = (frag.includes('geometryNormal') || isPBR || isClassicLit) ? 'geometryNormal' : 'normal';

    const inject = /* glsl */`
#include <lights_fragment_end>
{
  vec3 sssN = length(${normalExpr}) > 1e-6 ? normalize(${normalExpr}) : vec3(0.0, 1.0, 0.0);
  vec3 sssV = length(${viewDirExpr}) > 1e-6 ? normalize(${viewDirExpr}) : vec3(0.0, 0.0, 1.0);
  vec3 sssAccum = vec3(0.0);
  float sssDenom = max(1.0 + uSssWrap, 0.001);
  #if ( NUM_DIR_LIGHTS > 0 )
  {
    vec3 sssL;
    float sssNdl, sssWrapNdl, sssDiff, sssBack;
    #pragma unroll_loop_start
    for ( int i = 0; i < NUM_DIR_LIGHTS; i ++ ) {
      sssL = length(directionalLights[ i ].direction) > 1e-6 ? normalize(directionalLights[ i ].direction) : vec3(0.0, 1.0, 0.0);
      sssNdl = dot(sssN, sssL);
      sssWrapNdl = clamp((sssNdl + uSssWrap) / sssDenom, 0.0, 1.0);
      sssDiff = max(sssWrapNdl - max(sssNdl, 0.0), 0.0);
      sssBack = pow(max(clamp(dot(sssV, -sssL), 0.0, 1.0), 0.0001), 2.5) * clamp(1.0 - max(sssNdl, 0.0), 0.0, 1.0);
      sssAccum += directionalLights[ i ].color * (sssDiff * uSssStrength + sssBack * uSssRimStrength * 0.45);
    }
    #pragma unroll_loop_end
  }
  #endif
  #if ( NUM_POINT_LIGHTS > 0 )
  {
    vec3 sssToL, sssL;
    float sssDist, sssAtten, sssNdl, sssWrapNdl, sssDiff;
    #pragma unroll_loop_start
    for ( int i = 0; i < NUM_POINT_LIGHTS; i ++ ) {
      sssToL = pointLights[ i ].position - geometryPosition;
      sssDist = length(sssToL);
      sssL = sssDist > 1e-5 ? sssToL / sssDist : vec3(0.0, 1.0, 0.0);
      sssAtten = getDistanceAttenuation(sssDist, pointLights[ i ].distance, pointLights[ i ].decay);
      sssNdl = dot(sssN, sssL);
      sssWrapNdl = clamp((sssNdl + uSssWrap) / sssDenom, 0.0, 1.0);
      sssDiff = max(sssWrapNdl - max(sssNdl, 0.0), 0.0);
      sssAccum += pointLights[ i ].color * sssAtten * sssDiff * uSssStrength;
    }
    #pragma unroll_loop_end
  }
  #endif
  float sssNdv = clamp(dot(sssN, sssV), 0.0, 1.0);
  float sssFresnel = pow(max(1.0 - sssNdv, 0.0001), max(uSssRimPower, 0.001));
  vec3 sssBleed = uSssColor * (sssAccum * ${diffuseExpr} + vec3(sssFresnel * uSssRimStrength * 0.35));
  reflectedLight.indirectDiffuse += sssBleed;
}
`;

    shader.fragmentShader = frag
      .replace('#include <common>', decl)
      .replace('#include <lights_fragment_end>', inject);
  };

  // Safe recompile if material was already bound/compiled previously.
  try {
    material.needsUpdate = true;
  } catch {
    material.userData.__sssFallback = 'recompile_skipped';
  }

  return material;
}

/**
 * Builds a clean procedural studio softbox environment cubemap via PMREMGenerator.
 * Used as an offline/error fallback when an external .hdr cannot be loaded.
 */
function buildProceduralStudioEnv(THREE, renderer, pmrem) {
  const envScene = new THREE.Scene();
  envScene.background = new THREE.Color('#0c1220');

  const disposables = [];
  const makePanel = (color, intensity, w, h, pos, lookAt) => {
    const geo = new THREE.PlaneGeometry(w, h);
    const mat = new THREE.MeshBasicMaterial({
      color: new THREE.Color(color).multiplyScalar(intensity),
      side: THREE.DoubleSide,
      toneMapped: false,
    });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.position.set(pos[0], pos[1], pos[2]);
    mesh.lookAt(lookAt[0], lookAt[1], lookAt[2]);
    envScene.add(mesh);
    disposables.push(geo, mat);
  };

  // Overhead neutral softbox, warm front-3/4 key panel, cool opposite rim panel, subtle floor bounce.
  makePanel('#ffffff', 2.4, 12, 8, [0, 8, 0], [0, 0, 0]);
  makePanel('#ffe9cc', 3.0, 7, 6, [8, 4, 7], [0, 1, 0]);
  makePanel('#b8ddff', 2.2, 6, 8, [-9, 3, -5], [0, 1, 0]);
  makePanel('#3a4659', 0.8, 24, 24, [0, -4, 0], [0, 0, 0]);

  const rt = pmrem.fromScene(envScene, 0.04);
  for (const d of disposables) d.dispose();
  rt.texture.userData = { source: 'procedural_fallback', url: null };
  return rt.texture;
}

/**
 * Loads a Radiance .hdr environment map via RGBELoader and bakes it through PMREMGenerator.
 * Gracefully falls back to a procedural studio softbox environment if offline or load fails.
 * Returns the PMREM THREE.Texture (suitable for scene.environment / material.envMap).
 */
export async function loadStudioHDRI(THREE, renderer, url, opts = {}) {
  const pmrem = new THREE.PMREMGenerator(renderer);
  pmrem.compileEquirectangularShader();

  const applyEnv = (tex) => {
    if (opts.applyToScene) {
      opts.applyToScene.environment = tex;
      if (opts.setBackground) opts.applyToScene.background = tex;
    }
    return tex;
  };

  const allowFallback = opts.fallback !== false;
  const timeoutMs = Math.max(500, opts.timeoutMs ?? 8000);

  if (!url) {
    try {
      return applyEnv(buildProceduralStudioEnv(THREE, renderer, pmrem));
    } finally {
      pmrem.dispose();
    }
  }

  try {
    const loader = new RGBELoader();
    if (opts.crossOrigin) loader.setCrossOrigin(opts.crossOrigin);

    const hdrTexture = await new Promise((resolve, reject) => {
      let settled = false;
      const timer = setTimeout(() => {
        if (!settled) {
          settled = true;
          reject(new Error(`HDRI load timeout (${timeoutMs}ms): ${url}`));
        }
      }, timeoutMs);

      loader.load(
        url,
        (tex) => {
          if (settled) {
            tex.dispose();
            return;
          }
          settled = true;
          clearTimeout(timer);
          resolve(tex);
        },
        undefined,
        (err) => {
          if (settled) return;
          settled = true;
          clearTimeout(timer);
          reject(err instanceof Error ? err : new Error(String(err || `Failed to load HDRI: ${url}`)));
        }
      );
    });

    hdrTexture.mapping = THREE.EquirectangularReflectionMapping;
    const rt = pmrem.fromEquirectangular(hdrTexture);
    hdrTexture.dispose();
    rt.texture.userData = { source: 'hdri', url };
    return applyEnv(rt.texture);
  } catch (err) {
    if (!allowFallback) throw err;
    const fallbackTex = buildProceduralStudioEnv(THREE, renderer, pmrem);
    fallbackTex.userData.url = url;
    fallbackTex.userData.error = err instanceof Error ? err.message : String(err);
    return applyEnv(fallbackTex);
  } finally {
    pmrem.dispose();
  }
}

/**
 * Projects all 8 corners of Box3().setFromObject(object) into camera NDC [-1, 1].
 * Returns { visible, minX, maxX, minY, maxY, minZ, maxZ, coverage, clippedEdges, behindCamera }
 * so automated QA can catch clipped or off-screen hero props BEFORE rendering.
 */
export function measureNDCBounds(THREE, object, camera) {
  if (!object || !camera) {
    return {
      visible: false,
      minX: 0, maxX: 0, minY: 0, maxY: 0, minZ: 0, maxZ: 0,
      coverage: 0,
      clippedEdges: [],
      behindCamera: true,
      empty: true,
    };
  }

  camera.updateMatrixWorld(true);
  if (typeof camera.updateProjectionMatrix === 'function' && camera.projectionMatrix) {
    // Only refresh matrixWorldInverse; preserve caller projection settings.
    camera.matrixWorldInverse.copy(camera.matrixWorld).invert();
  }
  object.updateWorldMatrix(true, true);

  const box = new THREE.Box3().setFromObject(object);
  if (box.isEmpty()) {
    return {
      visible: false,
      minX: 0, maxX: 0, minY: 0, maxY: 0, minZ: 0, maxZ: 0,
      coverage: 0,
      clippedEdges: [],
      behindCamera: false,
      empty: true,
    };
  }

  const viewProj = new THREE.Matrix4().multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
  const { min, max } = box;
  const corners = [
    [min.x, min.y, min.z],
    [min.x, min.y, max.z],
    [min.x, max.y, min.z],
    [min.x, max.y, max.z],
    [max.x, min.y, min.z],
    [max.x, min.y, max.z],
    [max.x, max.y, min.z],
    [max.x, max.y, max.z],
  ];

  let minX = Infinity, maxX = -Infinity;
  let minY = Infinity, maxY = -Infinity;
  let minZ = Infinity, maxZ = -Infinity;
  let frontCount = 0;
  let behindCount = 0;

  const v = new THREE.Vector4();
  for (const [cx, cy, cz] of corners) {
    v.set(cx, cy, cz, 1.0).applyMatrix4(viewProj);
    if (v.w <= 1e-5) {
      behindCount++;
      continue;
    }
    frontCount++;
    const nx = v.x / v.w;
    const ny = v.y / v.w;
    const nz = v.z / v.w;
    if (nx < minX) minX = nx;
    if (nx > maxX) maxX = nx;
    if (ny < minY) minY = ny;
    if (ny > maxY) maxY = ny;
    if (nz < minZ) minZ = nz;
    if (nz > maxZ) maxZ = nz;
  }

  if (frontCount === 0) {
    return {
      visible: false,
      minX: 0, maxX: 0, minY: 0, maxY: 0, minZ: -1, maxZ: -1,
      coverage: 0,
      clippedEdges: ['behind'],
      behindCamera: true,
    };
  }

  const clippedEdges = [];
  if (behindCount > 0) clippedEdges.push('near', 'behind');
  if (minX < -1) clippedEdges.push('left');
  if (maxX > 1) clippedEdges.push('right');
  if (minY < -1) clippedEdges.push('bottom');
  if (maxY > 1) clippedEdges.push('top');
  if (minZ < -1 && !clippedEdges.includes('near')) clippedEdges.push('near');
  if (maxZ > 1) clippedEdges.push('far');

  // If straddling the camera near plane, expand clamped visible bounds conservatively.
  const visMinX = behindCount > 0 ? -1 : Math.max(-1, minX);
  const visMaxX = behindCount > 0 ? 1 : Math.min(1, maxX);
  const visMinY = behindCount > 0 ? -1 : Math.max(-1, minY);
  const visMaxY = behindCount > 0 ? 1 : Math.min(1, maxY);

  const visW = Math.max(0, visMaxX - visMinX);
  const visH = Math.max(0, visMaxY - visMinY);
  const coverage = Number(((visW * visH) / 4.0).toFixed(4));
  const depthVisible = maxZ >= -1 && minZ <= 1;
  const visible = visW > 0 && visH > 0 && (behindCount > 0 || depthVisible);

  const round = (n) => Number(n.toFixed(4));
  return {
    visible,
    minX: round(minX),
    maxX: round(maxX),
    minY: round(minY),
    maxY: round(maxY),
    minZ: round(minZ),
    maxZ: round(maxZ),
    coverage,
    clippedEdges,
    behindCamera: behindCount > 0,
  };
}
