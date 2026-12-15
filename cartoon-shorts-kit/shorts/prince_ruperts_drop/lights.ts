// Prince Rupert's Drop · LIGHTS: crisp sunlit forge porch + cool blue sky fill + warm hearth accent (zero sepia cast).
import * as THREE from "three";
import { palette, mountLight, skyBlend, paintedSky, type Light, type SkyBlend } from "../../kit/light";

export type Mode = "workshop" | "xray";

export type Lights = {
  light: Light;
  sky: SkyBlend | null;
  halo: THREE.Sprite;
  load: (url: (file: string) => string) => Promise<void>;
  update: (mode: Mode, cam: THREE.PerspectiveCamera) => {
    character: { color: string; ambient: string; shadow: string; shadowStrength: number; shadowLength: number };
  };
};

const haloTex = (() => {
  let t: THREE.CanvasTexture | null = null;
  return () => {
    if (t) return t;
    const c = document.createElement("canvas");
    c.width = c.height = 256;
    const g = c.getContext("2d")!;
    const gr = g.createRadialGradient(128, 128, 0, 128, 128, 128);
    gr.addColorStop(0, "rgba(255,255,255,1)");
    gr.addColorStop(0.15, "rgba(255,244,214,0.65)");
    gr.addColorStop(0.45, "rgba(255,232,190,0.20)");
    gr.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = gr;
    g.fillRect(0, 0, 256, 256);
    t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    return t;
  };
})();

export const mountWorkshopLights = (scene: THREE.Scene, gl: THREE.WebGLRenderer): Lights => {
  const PAL = palette("#fff8ee", "#4d648d", "#14b8a6");
  PAL.skyTop = new THREE.Color("#3b82d6");
  PAL.horizon = new THREE.Color("#f7dfbe");
  const sunVec = new THREE.Vector3(0.55, 0.72, 0.42).normalize();
  const light = mountLight(scene, gl, PAL, {
    sun: [sunVec.x, sunVec.y, sunVec.z],
    strength: 3.1,
    fill: 1.35,
    warm: "#fff2dc",
    skyCol: "#b8d6fc",
    groundCol: "#e6d8c4",
    map: 4096,
    soft: 1.6,
  });
  scene.fog = new THREE.Fog(new THREE.Color("#cde2f5"), 32, 190);
  const paint = paintedSky(scene, PAL, light.sunDir, { halo: 0.7 });
  paint.renderOrder = -9;

  const halo = new THREE.Sprite(
    new THREE.SpriteMaterial({
      map: haloTex(),
      color: "#ffd9a8",
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      fog: false,
      toneMapped: false,
      transparent: true,
      opacity: 0.28,
    })
  );
  halo.renderOrder = -8;
  halo.frustumCulled = false;
  scene.add(halo);

  let skyRef: SkyBlend | null = null;
  let envTex: THREE.Texture | null = null;
  let envAz = 0;

  return {
    light,
    sky: null,
    halo,
    load: async (url) => {
      skyRef = await skyBlend(scene, gl, [url("sky/kloppenheim_06_puresky_2k.hdr")], { envCap: 2.5 });
      const { RGBELoader } = await import("three/examples/jsm/loaders/RGBELoader.js");
      const tex = await new RGBELoader().setDataType(THREE.FloatType).loadAsync(url("sky/kloppenheim_06_puresky_2k.hdr"));
      const img = tex.image as unknown as { data: Float32Array; width: number; height: number };
      let best = -1;
      let bi = 0;
      for (let i = 0; i < img.width * img.height; i++) {
        const l = img.data[i * 4] + img.data[i * 4 + 1] + img.data[i * 4 + 2];
        if (l > best) { best = l; bi = i; }
      }
      const d2 = new Float32Array(img.data.length);
      for (let i = 0; i < d2.length; i++) d2[i] = Math.min(img.data[i], 2.5);
      const noSun = new THREE.DataTexture(d2, img.width, img.height, THREE.RGBAFormat, THREE.FloatType);
      noSun.mapping = THREE.EquirectangularReflectionMapping;
      noSun.flipY = tex.flipY;
      noSun.minFilter = noSun.magFilter = THREE.LinearFilter;
      noSun.needsUpdate = true;
      const pm = new THREE.PMREMGenerator(gl);
      envTex = pm.fromEquirectangular(noSun).texture;
      envAz = (((bi % img.width) + 0.5) / img.width - 0.5) * 2 * Math.PI;
      pm.dispose();
      noSun.dispose();
      tex.dispose();
      scene.environment = envTex;
      scene.environmentIntensity = 0.28;
      scene.environmentRotation.set(0, envAz - Math.atan2(sunVec.z, sunVec.x), 0);
      if (skyRef) {
        skyRef.set({ url: url("sky/kloppenheim_06_puresky_2k.hdr"), sunDir: sunVec, bg: 1.0 },
                   { url: url("sky/kloppenheim_06_puresky_2k.hdr"), sunDir: sunVec, bg: 1.0 }, 0);
      }
    },
    update: (mode, cam) => {
      const isXray = mode === "xray";
      light.sun.intensity = isXray ? 2.4 : 3.1;
      light.sky.intensity = isXray ? 1.55 : 1.35;
      scene.environmentIntensity = isXray ? 0.32 : 0.28;
      paint.visible = !isXray;
      halo.visible = !isXray;
      if (halo.visible) {
        halo.position.copy(cam.position).addScaledVector(light.sunDir, 600);
        halo.scale.setScalar(600 * 0.2);
      }
      light.fit(cam, 28, 12);
      return {
        character: isXray
          ? { color: "#eef6ff", ambient: "#94b4e2", shadow: "#1e2e5c", shadowStrength: 0.42, shadowLength: 1.2 }
          : { color: "#fff5e8", ambient: "#a8bde0", shadow: "#2b3a6d", shadowStrength: 0.48, shadowLength: 1.35 },
      };
    },
  };
};
