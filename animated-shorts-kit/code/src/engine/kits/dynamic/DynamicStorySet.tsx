// Dynamic story-driven 3D environments and custom hero props in the unified toon-ink look.
import React, {useMemo} from 'react';
import * as THREE from 'three';
import {LOOK_RAMP as ramp, lookToon} from '../../look/look';
import {type V3} from '../../core/clock';

const INK = '#241726';
const inkMat = new THREE.MeshBasicMaterial({color: INK, side: THREE.BackSide});

export type DynamicPropSpec = {
  id: string;
  shape: string;
  color: string;
  label?: string;
  emissive?: string;
  emissiveIntensity?: number;
  opacity?: number;
  x: number;
  y: number;
  z: number;
  sx: number;
  sy: number;
  sz: number;
  rx?: number;
  ry?: number;
  rz?: number;
  motion?: string;
};

export type RoomKind = 'none' | 'office' | 'apartment' | 'lab' | 'court' | 'vault';
export type OutdoorKind = 'none' | 'earth_crust' | 'ocean' | 'snow' | 'village' | 'space';

export const ROOM_ORIGIN: V3 = [92, 0, 8];
export const OUTDOOR_ORIGIN: V3 = [142, 0, 8];

const ToonMesh: React.FC<{
  geo: THREE.BufferGeometry;
  color: string;
  position?: V3;
  rotation?: V3;
  scale?: V3;
  emissive?: string;
  emissiveIntensity?: number;
  opacity?: number;
  inkScale?: number;
}> = ({geo, color, position = [0, 0, 0], rotation = [0, 0, 0], scale = [1, 1, 1], emissive, emissiveIntensity = 0.6, opacity = 1, inkScale = 1.035}) => {
  const mat = useMemo(() => {
    const opts: any = {color};
    if (emissive && emissive !== '#000000') {
      opts.emissive = emissive;
      opts.emissiveIntensity = emissiveIntensity;
    }
    if (opacity < 1) {
      opts.transparent = true;
      opts.opacity = opacity;
    }
    return opacity < 1 ? new THREE.MeshToonMaterial({gradientMap: ramp, ...opts}) : lookToon(opts, 0.5);
  }, [color, emissive, emissiveIntensity, opacity]);

  return (
    <group position={position} rotation={rotation} scale={scale}>
      <mesh geometry={geo} material={mat} castShadow receiveShadow />
      {opacity >= 0.99 && (
        <mesh geometry={geo} material={inkMat} scale={[inkScale, inkScale, inkScale]} />
      )}
    </group>
  );
};

const BOX = new THREE.BoxGeometry(1, 1, 1);
const CYL = new THREE.CylinderGeometry(0.5, 0.5, 1, 18);
const SPH = new THREE.SphereGeometry(0.5, 18, 14);
const CONE = new THREE.ConeGeometry(0.5, 1, 18);
const TOR = new THREE.TorusGeometry(0.45, 0.14, 10, 24);

/** Room interior anchored at ROOM_ORIGIN (`[92, 0, 8]`). Characters stand near z = 8.4..9.4 facing +z camera. */
export const DynamicRoomSet: React.FC<{kind: RoomKind; f: number}> = ({kind, f}) => {
  if (kind === 'none') return null;
  const [ox, , oz] = ROOM_ORIGIN;
  const wallCol = kind === 'lab' ? '#dce7ee' : (kind === 'vault' ? '#6b7280' : (kind === 'court' ? '#9a6842' : '#dfd2b8'));
  const floorCol = kind === 'lab' ? '#cad8e3' : (kind === 'vault' ? '#4b5563' : '#8d5b36');
  const t = f / 30;
  return (
    <group position={[ox, 0, oz]}>
      {/* Floor & base trim */}
      <ToonMesh geo={BOX} color={floorCol} position={[0, -0.1, 1.5]} scale={[14, 0.2, 10]} inkScale={1.01} />
      {/* Back wall & side wings */}
      <ToonMesh geo={BOX} color={wallCol} position={[0, 3.2, -3.2]} scale={[14, 6.6, 0.25]} inkScale={1.01} />
      <ToonMesh geo={BOX} color={wallCol} position={[-6.8, 3.2, 1.5]} scale={[0.25, 6.6, 10]} inkScale={1.01} />
      <ToonMesh geo={BOX} color={wallCol} position={[6.8, 3.2, 1.5]} scale={[0.25, 6.6, 10]} inkScale={1.01} />
      {/* Baseboard */}
      <ToonMesh geo={BOX} color="#4a2e1d" position={[0, 0.18, -3.02]} scale={[13.5, 0.36, 0.12]} />
      {/* Large Window with warm sky tint */}
      <ToonMesh geo={BOX} color="#5a3c26" position={[-2.2, 2.75, -3.0]} scale={[3.0, 2.3, 0.16]} />
      <mesh position={[-2.2, 2.75, -2.9]}>
        <boxGeometry args={[2.65, 1.95, 0.06]} />
        <meshBasicMaterial color="#bfe0f7" />
      </mesh>
      <ToonMesh geo={BOX} color="#5a3c26" position={[-2.2, 2.75, -2.85]} scale={[0.1, 2.0, 0.08]} />
      <ToonMesh geo={BOX} color="#5a3c26" position={[-2.2, 2.75, -2.85]} scale={[2.7, 0.1, 0.08]} />

      {/* Hero interior furniture pushed cleanly behind cast z (~ -1.6 to -0.7 local, actors at z = 0..1.4) */}
      {(kind === 'office' || kind === 'court' || kind === 'lab') && (
        <group position={[0.05, 0, -1.7]}>
          <ToonMesh geo={BOX} color={kind === 'lab' ? '#cbd5e1' : '#7a4526'} position={[0, 0.78, 0]} scale={[2.3, 0.12, 1.0]} />
          <ToonMesh geo={BOX} color="#4a2b18" position={[-0.95, 0.38, 0]} scale={[0.16, 0.76, 0.86]} />
          <ToonMesh geo={BOX} color="#4a2b18" position={[0.95, 0.38, 0]} scale={[0.16, 0.76, 0.86]} />
          {/* Monitor / lab panel */}
          <ToonMesh geo={BOX} color="#334155" position={[0.0, 1.2, -0.05]} scale={[0.95, 0.62, 0.08]} />
          <ToonMesh geo={BOX} color="#38bdf8" emissive="#0ea5e9" emissiveIntensity={0.65} position={[0.0, 1.2, 0.0]} scale={[0.82, 0.48, 0.03]} inkScale={1.01} />
        </group>
      )}
      {kind === 'apartment' && (
        <group position={[0, 0, -1.85]}>
          {/* Fridge + couch accent framed neatly inside 9:16 */}
          <ToonMesh geo={BOX} color="#e2e8f0" position={[1.15, 1.15, 0]} scale={[0.95, 2.3, 0.85]} />
          <ToonMesh geo={BOX} color="#94a3b8" position={[1.15, 1.35, 0.44]} scale={[0.88, 0.04, 0.04]} />
          <ToonMesh geo={BOX} color="#2f6f73" position={[-0.75, 0.42, 0.1]} scale={[1.9, 0.55, 0.9]} />
          <ToonMesh geo={BOX} color="#26595c" position={[-0.75, 0.88, -0.22]} scale={[1.9, 0.72, 0.25]} />
        </group>
      )}
      {kind === 'vault' && (
        <group position={[0, 1.65, -2.95]}>
          <ToonMesh geo={CYL} color="#475569" rotation={[Math.PI / 2, t * 0.4, 0]} scale={[2.4, 0.3, 2.4]} />
          <ToonMesh geo={TOR} color="#eab308" position={[0, 0, 0.18]} scale={[0.9, 0.9, 0.9]} />
        </group>
      )}
    </group>
  );
};

/** Outdoor & Science sets anchored at OUTDOOR_ORIGIN (`[142, 0, 8]`). */
export const DynamicOutdoorSet: React.FC<{kind: OutdoorKind; f: number}> = ({kind, f}) => {
  if (kind === 'none') return null;
  const [ox, , oz] = OUTDOOR_ORIGIN;
  const t = f / 30;

  return (
    <group position={[ox, 0, oz]}>
      {kind === 'earth_crust' ? (
        <group>
          {/* Surface soil deck + cut-away geological cross-section behind characters */}
          <ToonMesh geo={BOX} color="#785334" position={[0, -0.15, 1.5]} scale={[18, 0.3, 12]} inkScale={1.01} />
          {/* Glowing borehole fissure & core pit center-stage */}
          <ToonMesh geo={CYL} color="#dc2626" emissive="#f97316" emissiveIntensity={0.95 + 0.35 * Math.sin(t * 5)} position={[0, 0.03, -0.55]} scale={[1.25, 0.08, 1.25]} />
          {/* Background cutaway rock wall */}
          <ToonMesh geo={BOX} color="#4d7c0f" position={[0, 3.85, -3.2]} scale={[15, 0.55, 1.8]} />
          <ToonMesh geo={BOX} color="#7c4a26" position={[0, 2.7, -3.2]} scale={[15, 1.75, 1.7]} />
          <ToonMesh geo={BOX} color="#57534e" position={[0, 1.35, -3.2]} scale={[15, 1.0, 1.7]} />
          <ToonMesh geo={BOX} color="#ea580c" emissive="#dc2626" emissiveIntensity={0.85 + 0.25 * Math.sin(t * 4)} position={[0, 0.4, -3.1]} scale={[15, 0.95, 1.8]} />
          {/* Spinning Geothermal Drill Rig centered behind cast for 9:16 visibility */}
          <group position={[0.05, 0, -1.75]}>
            <ToonMesh geo={BOX} color="#facc15" position={[0, 2.45, 0]} scale={[1.1, 0.72, 0.9]} />
            <ToonMesh geo={CYL} color="#94a3b8" position={[0, 1.4, 0]} rotation={[0, t * 8, 0]} scale={[0.38, 1.8, 0.38]} />
            <ToonMesh geo={CONE} color="#cbd5e1" position={[0, 0.38, 0]} rotation={[Math.PI, t * 10, 0]} scale={[0.56, 0.9, 0.56]} />
          </group>
        </group>
      ) : kind === 'ocean' ? (
        <group>
          {/* Wooden ship deck in foreground, deep ocean waves behind */}
          <ToonMesh geo={BOX} color="#8a5a32" position={[0, -0.1, 1.4]} scale={[14, 0.22, 9]} inkScale={1.01} />
          <ToonMesh geo={BOX} color="#1d4ed8" position={[0, -0.35, -6.5]} scale={[36, 0.4, 10]} inkScale={1.01} />
          {[-4, -1.5, 1.5, 4].map((wx, wi) => (
            <ToonMesh
              key={wi}
              geo={SPH}
              color="#38bdf8"
              position={[wx + Math.sin(t * 1.8 + wi) * 0.4, 0.05 + Math.cos(t * 2.5 + wi) * 0.14, -4.4]}
              scale={[2.6, 0.5, 1.2]}
            />
          ))}
          <ToonMesh geo={BOX} color="#78350f" position={[0, 0.55, -2.5]} scale={[14, 0.95, 0.3]} />
        </group>
      ) : kind === 'snow' ? (
        <group>
          <ToonMesh geo={BOX} color="#e2e8f0" position={[0, -0.1, 1.5]} scale={[20, 0.22, 14]} inkScale={1.01} />
          {[-5, -2, 2.5, 5.5].map((hx, hi) => (
            <ToonMesh key={hi} geo={CONE} color={hi % 2 === 0 ? '#f1f5f9' : '#334155'} position={[hx, 1.7 + (hi % 2) * 0.6, -5.0]} scale={[3.4, 3.6, 3.4]} />
          ))}
        </group>
      ) : (
        <group>
          {/* Open green landscape / village plaza / cosmos floor */}
          <ToonMesh geo={BOX} color={kind === 'space' ? '#1e1b4b' : '#4d7c4f'} position={[0, -0.1, 1.5]} scale={[22, 0.22, 16]} inkScale={1.01} />
          {kind !== 'space' && (
            <>
              <ToonMesh geo={BOX} color="#a89e8e" position={[0, 0.02, 1.4]} scale={[5.5, 0.05, 10]} inkScale={1.01} />
              {[-4.2, 4.2].map((tx, ti) => (
                <group key={ti} position={[tx, 0, -2.8]}>
                  <ToonMesh geo={CYL} color="#6b4226" position={[0, 1.1, 0]} scale={[0.32, 2.2, 0.32]} />
                  <ToonMesh geo={SPH} color="#2f6f53" position={[0, 2.5, 0]} scale={[1.9, 1.6, 1.9]} />
                </group>
              ))}
            </>
          )}
          {kind === 'space' && (
            <ToonMesh geo={SPH} color="#3b82f6" emissive="#1d4ed8" emissiveIntensity={0.45} position={[3.2, 2.8, -5.2]} rotation={[0, t * 0.4, 0]} scale={[2.6, 2.6, 2.6]} />
          )}
        </group>
      )}
    </group>
  );
};

/** Render story-specific custom props placed around the active stage origin. */
export const DynamicCustomProps: React.FC<{items: DynamicPropSpec[]; f: number}> = ({items, f}) => {
  const t = f / 30;
  return (
    <group>
      {items.map((p, idx) => {
        const anim = (p.motion || 'static').toLowerCase();
        const dy = anim === 'bob' ? Math.sin(t * 3.0 + idx) * 0.09 : (anim === 'rise' ? ((t * 0.4) % 0.6) : 0);
        const ry = (p.ry ?? 0) + (anim === 'spin' ? t * 3.8 : 0);
        const pulseS = anim === 'pulse' ? 1.0 + Math.sin(t * 5.0 + idx) * 0.09 : 1.0;
        const dx = anim === 'travel_x' ? Math.sin(t * 2.0 + idx) * 0.4 : 0;
        const geo =
          p.shape === 'cylinder' || p.shape === 'light_beam' || p.shape === 'stopwatch_dial' ? CYL :
          p.shape === 'sphere' || p.shape === 'glow_halo' || p.shape === 'planet_ringed' ? SPH :
          p.shape === 'cone' ? CONE :
          p.shape === 'torus' || p.shape === 'ring' ? TOR :
          BOX;
        const rot: V3 = p.shape === 'stopwatch_dial'
          ? [Math.PI / 2, ry, p.rz ?? 0]
          : [p.rx ?? 0, ry, p.rz ?? 0];
        return (
          <ToonMesh
            key={p.id || idx}
            geo={geo}
            color={p.color || '#f2992a'}
            emissive={p.emissive}
            emissiveIntensity={p.emissiveIntensity ?? 0.6}
            opacity={p.opacity ?? 1}
            position={[p.x + dx, p.y + dy, p.z]}
            rotation={rot}
            scale={[
              Math.max(0.08, p.sx * pulseS),
              Math.max(0.08, (p.shape === 'stopwatch_dial' ? Math.min(0.14, p.sz) : p.sy) * pulseS),
              Math.max(0.08, (p.shape === 'stopwatch_dial' ? p.sy : p.sz) * pulseS),
            ]}
          />
        );
      })}
    </group>
  );
};
