// Dynamic story-driven 3D environments and custom hero props in the unified toon-ink look.
import React, {useMemo} from 'react';
import * as THREE from 'three';
import {LOOK_RAMP as ramp, lookToon} from '../../look/look';
import {type V3} from '../../core/clock';
import {AnimTreeProp, BookshelfWall} from './CanvasProps';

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

export type RoomKind = 'none' | 'office' | 'apartment' | 'lab' | 'court' | 'vault' | 'library';
export type OutdoorKind = 'none' | 'earth_crust' | 'ocean' | 'snow' | 'village' | 'space' | 'desert' | 'airfield' | 'forest';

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
  gloss?: number;
}> = ({geo, color, position = [0, 0, 0], rotation = [0, 0, 0], scale = [1, 1, 1], emissive, emissiveIntensity = 0.6, opacity = 1, inkScale = 1.035, gloss = 0.06}) => {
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
    return opacity < 1 ? new THREE.MeshToonMaterial({gradientMap: ramp, ...opts}) : lookToon(opts, gloss);
  }, [color, emissive, emissiveIntensity, opacity, gloss]);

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
  const wallCol = kind === 'lab' ? '#dce7ee' : (kind === 'vault' ? '#6b7280' : (kind === 'library' ? '#4a3525' : (kind === 'court' ? '#9a6842' : '#dfd2b8')));
  const floorCol = kind === 'lab' ? '#cad8e3' : (kind === 'vault' ? '#4b5563' : (kind === 'library' ? '#5c3318' : '#8d5b36'));
  const t = f / 30;
  return (
    <group position={[ox, 0, oz]}>
      {/* Floor & base trim */}
      <ToonMesh geo={BOX} color={floorCol} position={[0, -0.1, 1.5]} scale={[14, 0.2, 10]} inkScale={1.01} gloss={0} />
      {/* Woven area rug + framed wall art + potted corner greenery */}
      <ToonMesh geo={BOX} color={kind === 'lab' ? '#64748b' : (kind === 'vault' ? '#7f1d1d' : '#9a3412')} position={[0, 0.008, 0.2]} scale={[3.8, 0.02, 2.5]} inkScale={1.01} gloss={0} />
      <ToonMesh geo={BOX} color="#fed7aa" position={[0, 0.012, 0.2]} scale={[3.4, 0.016, 2.15]} inkScale={1.005} gloss={0} />
      {kind !== 'vault' && (
        <group position={[1.95, 0, -2.35]}>
          <ToonMesh geo={CYL} color="#92400e" position={[0, 0.28, 0]} scale={[0.42, 0.56, 0.42]} gloss={0} />
          <ToonMesh geo={SPH} color="#15803d" position={[0, 0.78, 0]} scale={[0.68, 0.74, 0.68]} gloss={0} />
          <ToonMesh geo={SPH} color="#22c55e" position={[0.16, 0.96, 0.08]} scale={[0.45, 0.48, 0.45]} gloss={0} />
        </group>
      )}
      {kind !== 'lab' && kind !== 'library' && (
        <group position={[1.85, 2.75, -3.02]}>
          <ToonMesh geo={BOX} color="#451a03" position={[0, 0, 0]} scale={[1.45, 1.05, 0.08]} gloss={0} />
          <ToonMesh geo={BOX} color="#fef3c7" position={[0, 0, 0.04]} scale={[1.22, 0.82, 0.03]} inkScale={1.01} gloss={0} />
          <ToonMesh geo={SPH} color="#0284c7" position={[-0.2, 0.05, 0.06]} scale={[0.42, 0.32, 0.02]} inkScale={1.0} gloss={0} />
        </group>
      )}
      {/* Back wall & side wings */}
      <ToonMesh geo={BOX} color={wallCol} position={[0, 3.2, -3.2]} scale={[14, 6.6, 0.25]} inkScale={1.01} gloss={0} />
      <ToonMesh geo={BOX} color={wallCol} position={[-6.8, 3.2, 1.5]} scale={[0.25, 6.6, 10]} inkScale={1.01} gloss={0} />
      <ToonMesh geo={BOX} color={wallCol} position={[6.8, 3.2, 1.5]} scale={[0.25, 6.6, 10]} inkScale={1.01} gloss={0} />
      {/* Baseboard */}
      <ToonMesh geo={BOX} color="#4a2e1d" position={[0, 0.18, -3.02]} scale={[13.5, 0.36, 0.12]} gloss={0} />
      {/* Large Window with warm sky tint & warm window beam */}
      <ToonMesh geo={BOX} color="#5a3c26" position={[-2.2, 2.75, -3.0]} scale={[3.0, 2.3, 0.16]} gloss={0} />
      <mesh position={[-2.2, 2.75, -2.9]}>
        <boxGeometry args={[2.65, 1.95, 0.06]} />
        <meshBasicMaterial color="#cde7fa" />
      </mesh>
      <mesh position={[-1.4, 1.6, -1.6]} rotation={[0.42, 0.18, -0.22]}>
        <planeGeometry args={[2.2, 3.4]} />
        <meshBasicMaterial color="#fef08a" transparent opacity={0.14} depthWrite={false} side={THREE.DoubleSide} />
      </mesh>
      <ToonMesh geo={BOX} color="#5a3c26" position={[-2.2, 2.75, -2.85]} scale={[0.1, 2.0, 0.08]} gloss={0} />
      <ToonMesh geo={BOX} color="#5a3c26" position={[-2.2, 2.75, -2.85]} scale={[2.7, 0.1, 0.08]} gloss={0} />

      {/* Hero interior furniture pushed cleanly behind cast z (~ -1.6 to -0.7 local, actors at z = 0..1.4) */}
      {(kind === 'office' || kind === 'court' || kind === 'lab') && (
        <group position={[0.05, 0, -1.7]}>
          <ToonMesh geo={BOX} color={kind === 'lab' ? '#cbd5e1' : '#7a4526'} position={[0, 0.78, 0]} scale={[2.3, 0.12, 1.0]} />
          <ToonMesh geo={BOX} color="#4a2b18" position={[-0.95, 0.38, 0]} scale={[0.16, 0.76, 0.86]} />
          <ToonMesh geo={BOX} color="#4a2b18" position={[0.95, 0.38, 0]} scale={[0.16, 0.76, 0.86]} />
          {/* Monitor / lab oscilloscope + side test tubes */}
          <ToonMesh geo={BOX} color="#334155" position={[0.0, 1.2, -0.05]} scale={[0.95, 0.62, 0.08]} />
          <ToonMesh geo={BOX} color={kind === 'lab' ? '#f97316' : '#38bdf8'} emissive={kind === 'lab' ? '#ea580c' : '#0ea5e9'} emissiveIntensity={0.65} position={[0.0, 1.2, 0.0]} scale={[0.82, 0.48, 0.03]} inkScale={1.01} />
          {kind === 'lab' && (
            <>
              <ToonMesh geo={BOX} color="#1e293b" position={[1.45, 2.55, -1.2]} scale={[2.0, 1.45, 0.1]} />
              <ToonMesh geo={BOX} color="#0f766e" position={[1.45, 2.55, -1.14]} scale={[1.82, 1.25, 0.04]} inkScale={1.01} />
              <ToonMesh geo={CYL} color="#38bdf8" emissive="#0284c7" emissiveIntensity={0.5} position={[-0.85, 1.02, 0.12]} scale={[0.12, 0.38, 0.12]} />
              <ToonMesh geo={CYL} color="#ef4444" emissive="#dc2626" emissiveIntensity={0.5} position={[-0.68, 1.02, 0.12]} scale={[0.12, 0.38, 0.12]} />
            </>
          )}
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
      {kind === 'library' && (
        <group>
          <BookshelfWall position={[-1.4, 0, -2.65]} width={2.8} height={3.5} shelves={4} />
          <BookshelfWall position={[1.55, 0, -2.65]} width={2.8} height={3.5} shelves={4} />
          {/* Warm antique reading table & glowing brass desk lamp */}
          <ToonMesh geo={BOX} color="#6b3e22" position={[0, 0.78, -1.2]} scale={[2.2, 0.12, 0.95]} />
          <ToonMesh geo={BOX} color="#4a2b18" position={[-0.9, 0.38, -1.2]} scale={[0.16, 0.76, 0.8]} />
          <ToonMesh geo={BOX} color="#4a2b18" position={[0.9, 0.38, -1.2]} scale={[0.16, 0.76, 0.8]} />
          <ToonMesh geo={CYL} color="#b45309" position={[-0.78, 1.05, -1.3]} scale={[0.08, 0.45, 0.08]} />
          <ToonMesh geo={CONE} color="#15803d" emissive="#fde047" emissiveIntensity={0.45} position={[-0.78, 1.32, -1.3]} scale={[0.42, 0.25, 0.42]} />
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
      {/* Sky dome backdrop, sun halo, drifting clouds & rolling horizon ridges so every outdoor scene has rich depth */}
      {kind !== 'space' && (
        <group>
          <mesh position={[0, 6.5, -15.5]}>
            <planeGeometry args={[46, 20]} />
            <meshBasicMaterial color={kind === 'desert' ? '#93c5fd' : (kind === 'snow' ? '#bae6fd' : '#7dd3fc')} />
          </mesh>
          <mesh position={[0, 1.9, -15.2]}>
            <planeGeometry args={[46, 7.5]} />
            <meshBasicMaterial color={kind === 'desert' ? '#fde68a' : '#dbeafe'} transparent opacity={0.62} />
          </mesh>
          {/* Warm golden sun disc */}
          <mesh position={[3.6, 5.7, -14.2]}>
            <circleGeometry args={[0.92, 24]} />
            <meshBasicMaterial color="#fef08a" />
          </mesh>
          <mesh position={[3.6, 5.7, -14.15]}>
            <circleGeometry args={[0.56, 24]} />
            <meshBasicMaterial color="#fffbeb" />
          </mesh>
          {/* Drifting sunlit fluffy clouds */}
          {[
            {x: -5.4, y: 5.5, z: -12.4, s: 1.05},
            {x: -1.4, y: 6.1, z: -13.2, s: 0.92},
            {x: 2.1, y: 5.1, z: -12.0, s: 0.85},
            {x: 5.8, y: 5.8, z: -12.8, s: 1.0},
          ].map((cl, ci) => {
            const cx = cl.x + Math.sin(t * 0.25 + ci * 1.7) * 0.45;
            return (
              <group key={ci} position={[cx, cl.y, cl.z]} scale={[cl.s, cl.s, 0.35]}>
                <mesh position={[0, 0, 0]}>
                  <sphereGeometry args={[0.92, 12, 10]} />
                  <meshBasicMaterial color="#ffffff" />
                </mesh>
                <mesh position={[-0.75, -0.14, 0]}>
                  <sphereGeometry args={[0.68, 12, 10]} />
                  <meshBasicMaterial color="#f8fafc" />
                </mesh>
                <mesh position={[0.78, -0.12, 0]}>
                  <sphereGeometry args={[0.72, 12, 10]} />
                  <meshBasicMaterial color="#f8fafc" />
                </mesh>
              </group>
            );
          })}
          {/* Multi-layer hazy distant mountain/forest hills */}
          {[-7.5, -2.5, 2.8, 7.6].map((hx, hi) => (
            <ToonMesh
              key={'mh' + hi}
              geo={SPH}
              color={kind === 'desert' ? (hi % 2 === 0 ? '#c28e52' : '#a16207') : (kind === 'snow' ? '#94a3b8' : (hi % 2 === 0 ? '#2b5e46' : '#1e4633'))}
              position={[hx, 0.9 + (hi % 2) * 0.45, -10.4]}
              scale={[8.8, 3.8 + (hi % 2) * 0.9, 2.8]}
              inkScale={1.01}
              gloss={0}
            />
          ))}
        </group>
      )}
      {kind === 'earth_crust' ? (
        <group>
          {/* Surface crust deck + cut-away geological rock strata behind characters */}
          <ToonMesh geo={BOX} color="#5c3d28" position={[0, -0.15, 1.5]} scale={[18, 0.3, 12]} inkScale={1.01} />
          {/* Glowing magma borehole pit slightly left behind cast so center hero gauges/boards stay unobstructed */}
          <ToonMesh geo={CYL} color="#991b1b" emissive="#ea580c" emissiveIntensity={1.05 + 0.35 * Math.sin(t * 6)} position={[-1.25, 0.03, -1.35]} scale={[1.25, 0.09, 1.25]} />
          <ToonMesh geo={TOR} color="#44403c" position={[-1.25, 0.08, -1.35]} rotation={[Math.PI / 2, 0, 0]} scale={[1.38, 1.38, 0.35]} />
          {/* Rising glowing heat embers out of the borehole */}
          {[-1.48, -1.25, -1.02].map((ex, ei) => (
            <ToonMesh
              key={ei}
              geo={SPH}
              color="#fbbf24"
              emissive="#f97316"
              emissiveIntensity={1.1}
              position={[ex + Math.sin(t * 3 + ei) * 0.08, 0.25 + ((t * 1.1 + ei * 0.33) % 1.2), -1.35]}
              scale={[0.14, 0.14, 0.14]}
            />
          ))}
          {/* Stratified Earth Crust walls + flanking rock cliffs */}
          <ToonMesh geo={BOX} color="#4d7c0f" position={[0, 3.85, -3.2]} scale={[15, 0.55, 1.8]} />
          <ToonMesh geo={BOX} color="#7c4a26" position={[0, 2.7, -3.2]} scale={[15, 1.75, 1.7]} />
          <ToonMesh geo={BOX} color="#57534e" position={[0, 1.35, -3.2]} scale={[15, 1.0, 1.7]} />
          <ToonMesh geo={BOX} color="#ea580c" emissive="#dc2626" emissiveIntensity={0.9 + 0.25 * Math.sin(t * 4)} position={[0, 0.4, -3.1]} scale={[15, 0.95, 1.8]} />
          <ToonMesh geo={SPH} color="#44403c" position={[-2.15, 0.55, -2.0]} scale={[1.4, 1.15, 1.2]} />
          <ToonMesh geo={SPH} color="#57534e" position={[2.15, 0.65, -2.05]} scale={[1.45, 1.25, 1.25]} />
          {/* Vibrating Spinning Geothermal Drill Rig offset cleanly left so center gauges/boards never collide */}
          <group position={[-1.25, Math.sin(t * 28) * 0.03, -1.35]}>
            <ToonMesh geo={BOX} color="#facc15" position={[0, 2.5, 0]} scale={[0.92, 0.62, 0.78]} />
            <ToonMesh geo={BOX} color="#dc2626" emissive="#ef4444" emissiveIntensity={0.6 + 0.5 * Math.sin(t * 8)} position={[0, 2.92, 0.28]} scale={[0.26, 0.2, 0.26]} />
            <ToonMesh geo={CYL} color="#94a3b8" position={[0, 1.45, 0]} rotation={[0, t * 10, 0]} scale={[0.34, 1.8, 0.34]} />
            <ToonMesh geo={CONE} color="#cbd5e1" position={[0, 0.42, 0]} rotation={[Math.PI, t * 14, 0]} scale={[0.52, 0.9, 0.52]} />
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
      ) : kind === 'desert' ? (
        <group>
          {/* Warm sandy desert terrain + matte boulders + cacti + distant dunes */}
          <ToonMesh geo={BOX} color="#d9a86c" position={[0, -0.12, 1.5]} scale={[26, 0.24, 18]} inkScale={1.01} gloss={0} />
          <ToonMesh geo={SPH} color="#c28e52" position={[-3.2, 0.2, -5.0]} scale={[4.8, 1.6, 3.2]} gloss={0} />
          <ToonMesh geo={SPH} color="#c28e52" position={[3.4, 0.3, -5.4]} scale={[5.4, 1.9, 3.4]} gloss={0} />
          {[-2.8, 2.95].map((cx, ci) => (
            <group key={ci} position={[cx, 0, -2.4 - ci * 0.4]} scale={[0.9, 0.9, 0.9]}>
              <ToonMesh geo={CYL} color="#15803d" position={[0, 0.85, 0]} scale={[0.32, 1.7, 0.32]} gloss={0} />
              <ToonMesh geo={CYL} color="#15803d" position={[-0.28, 0.95, 0]} scale={[0.18, 0.55, 0.18]} gloss={0} />
              <ToonMesh geo={BOX} color="#15803d" position={[-0.14, 0.72, 0]} scale={[0.28, 0.16, 0.16]} gloss={0} />
              <ToonMesh geo={CYL} color="#15803d" position={[0.28, 1.1, 0]} scale={[0.18, 0.5, 0.18]} gloss={0} />
              <ToonMesh geo={BOX} color="#15803d" position={[0.14, 0.88, 0]} scale={[0.28, 0.16, 0.16]} gloss={0} />
            </group>
          ))}
          <ToonMesh geo={SPH} color="#a16207" position={[-1.9, 0.25, -2.1]} scale={[0.95, 0.52, 0.75]} gloss={0} />
          <ToonMesh geo={CYL} color="#0f766e" position={[0, 0.52, -1.75]} rotation={[0, 0, Math.PI / 2]} scale={[0.38, 6.2, 0.38]} gloss={0.1} />
          <ToonMesh geo={TOR} color="#0f766e" position={[0, 0.52, -1.75]} rotation={[0, 0, 0]} scale={[1.35, 1.35, 0.45]} gloss={0.1} />
        </group>
      ) : kind === 'airfield' ? (
        <group>
          <ToonMesh geo={BOX} color="#3a6e3e" position={[0, -0.12, 1.5]} scale={[24, 0.24, 18]} inkScale={1.01} gloss={0} />
          <ToonMesh geo={BOX} color="#64748b" position={[0, 0.02, 0.5]} scale={[4.4, 0.05, 14]} inkScale={1.01} gloss={0} />
          {[-1.5, 0.3, 2.1].map((dz, di) => (
            <ToonMesh key={di} geo={BOX} color="#e2e8f0" position={[0, 0.048, dz]} scale={[0.18, 0.015, 0.9]} inkScale={1.0} gloss={0} />
          ))}
          {/* Wooden Hangar + wind sock + red triplane tail */}
          <ToonMesh geo={BOX} color="#78350f" position={[-1.6, 1.55, -3.7]} scale={[4.4, 3.1, 2.4]} gloss={0} />
          <ToonMesh geo={CYL} color="#dc2626" position={[1.55, 0.72, -2.2]} rotation={[0, -0.45, Math.PI / 2]} scale={[0.42, 2.2, 0.42]} gloss={0.2} />
          <ToonMesh geo={BOX} color="#dc2626" position={[1.55, 1.05, -2.2]} rotation={[0, -0.45, 0]} scale={[0.55, 0.08, 2.6]} gloss={0.2} />
        </group>
      ) : kind === 'forest' ? (
        <group>
          {/* Lush matte emerald forest clearing + narrow stone footpath + cobblestone pavers + rustic split-rail fence & lanterns */}
          <ToonMesh geo={BOX} color="#2d6a3e" position={[0, -0.12, 1.5]} scale={[26, 0.24, 18]} inkScale={1.01} gloss={0} />
          <ToonMesh geo={BOX} color="#245532" position={[0, 0.0, -5.2]} scale={[24, 0.26, 5.2]} inkScale={1.01} gloss={0} />
          {/* Narrow natural footpath + stepping stones instead of flat orange slab */}
          <ToonMesh geo={BOX} color="#78716c" position={[0, 0.018, 1.1]} scale={[1.85, 0.04, 11.5]} inkScale={1.01} gloss={0} />
          {[
            {x: -0.42, z: 1.55, s: 0.48},
            {x: 0.36, z: 0.75, s: 0.42},
            {x: -0.28, z: -0.15, s: 0.5},
            {x: 0.38, z: -1.1, s: 0.44},
            {x: -0.22, z: -2.05, s: 0.46},
          ].map((st, si) => (
            <ToonMesh key={si} geo={CYL} color={si % 2 === 0 ? '#a8a29e' : '#94a3b8'} position={[st.x, 0.042, st.z]} scale={[st.s, 0.025, st.s * 0.85]} inkScale={1.02} gloss={0} />
          ))}
          {/* Rustic weathered wooden split-rail fence across midground + warm glowing cottage lanterns */}
          {[-3.2, -1.9, -0.6, 0.6, 1.9, 3.2].map((fx, fi) => (
            <ToonMesh key={'fp' + fi} geo={CYL} color="#4a3728" position={[fx, 0.42, -2.7]} scale={[0.13, 0.84, 0.13]} gloss={0} />
          ))}
          <ToonMesh geo={BOX} color="#5c4635" position={[0, 0.62, -2.7]} scale={[6.8, 0.09, 0.07]} gloss={0} />
          <ToonMesh geo={BOX} color="#4a3728" position={[0, 0.32, -2.7]} scale={[6.8, 0.08, 0.06]} gloss={0} />
          {[-1.9, 1.9].map((lx, li) => (
            <group key={'fl' + li} position={[lx, 0.92, -2.7]}>
              <ToonMesh geo={BOX} color="#334155" position={[0, 0.1, 0]} scale={[0.18, 0.22, 0.18]} gloss={0.1} />
              <ToonMesh geo={SPH} color="#fef08a" emissive="#f59e0b" emissiveIntensity={1.15} position={[0, 0.08, 0]} scale={[0.14, 0.14, 0.14]} inkScale={1.0} gloss={0} />
            </group>
          ))}
          {/* Multi-layered matte AnimTreeProp woodland ring (never plastic single balls) */}
          <AnimTreeProp position={[-2.65, 0, -3.55]} scale={0.95} />
          <AnimTreeProp position={[2.65, 0, -3.65]} scale={0.98} />
          <AnimTreeProp position={[-4.35, 0, -4.6]} scale={1.15} />
          <AnimTreeProp position={[4.35, 0, -4.7]} scale={1.12} />
          <AnimTreeProp position={[0.15, 0, -5.6]} scale={1.25} />
          {/* Foreground/midground bushy undergrowth, mossy boulders & wildflower tufts */}
          {[
            {x: -2.05, z: -1.85, s: 0.72, c: '#15803d'},
            {x: -1.55, z: -2.25, s: 0.56, c: '#166534'},
            {x: 1.75, z: -2.15, s: 0.68, c: '#15803d'},
            {x: 2.25, z: -1.75, s: 0.55, c: '#14532d'},
          ].map((b, bi) => (
            <ToonMesh key={'bu' + bi} geo={SPH} color={b.c} position={[b.x, b.s * 0.35, b.z]} scale={[b.s * 1.25, b.s * 0.78, b.s]} gloss={0} />
          ))}
          <ToonMesh geo={SPH} color="#64748b" position={[-1.45, 0.22, -1.65]} scale={[0.68, 0.45, 0.56]} gloss={0} />
          <ToonMesh geo={SPH} color="#475569" position={[1.48, 0.19, -1.72]} scale={[0.58, 0.38, 0.48]} gloss={0} />
          {[
            {x: -1.25, z: 0.35, c: '#fde047'},
            {x: -1.45, z: -0.45, c: '#f8fafc'},
            {x: 1.28, z: 0.15, c: '#fde047'},
            {x: 1.55, z: -0.75, c: '#f472b6'},
          ].map((fl, fi) => (
            <ToonMesh key={'fw' + fi} geo={SPH} color={fl.c} position={[fl.x, 0.08, fl.z]} scale={[0.12, 0.09, 0.12]} inkScale={1.01} gloss={0} />
          ))}
        </group>
      ) : (
        <group>
          {/* Detailed Cobblestone Village Plaza OR Space Cosmos */}
          <ToonMesh geo={BOX} color={kind === 'space' ? '#1e1b4b' : '#336b3e'} position={[0, -0.1, 1.5]} scale={[24, 0.22, 18]} inkScale={1.01} gloss={0} />
          {kind !== 'space' && (
            <>
              <ToonMesh geo={BOX} color="#8b857e" position={[0, 0.018, 1.0]} scale={[3.4, 0.045, 11]} inkScale={1.01} gloss={0} />
              {[-0.85, 0.0, 0.85].map((px, pi) => (
                <ToonMesh key={'vp' + pi} geo={BOX} color="#a8a29e" position={[px, 0.043, -0.5 + (pi % 2) * 0.6]} scale={[0.62, 0.015, 0.55]} inkScale={1.01} gloss={0} />
              ))}
              {/* Cozy background cottages + park bench + vintage streetlamp + lush village trees */}
              {[-3.1, 3.1].map((hx, hi) => (
                <group key={'vh' + hi} position={[hx, 0, -4.7]}>
                  <ToonMesh geo={BOX} color={hi === 0 ? '#f1e4c9' : '#e2d4b7'} position={[0, 1.1, 0]} scale={[2.4, 2.2, 1.8]} gloss={0} />
                  <ToonMesh geo={CONE} color={hi === 0 ? '#7c3f28' : '#7f2424'} position={[0, 2.7, 0]} rotation={[0, Math.PI / 4, 0]} scale={[2.9, 1.25, 2.3]} gloss={0} />
                  <ToonMesh geo={BOX} color="#fef08a" emissive="#f59e0b" emissiveIntensity={0.65} position={[-0.45, 1.35, 0.92]} scale={[0.45, 0.45, 0.06]} inkScale={1.01} gloss={0} />
                  <ToonMesh geo={BOX} color="#78350f" position={[0.42, 0.68, 0.92]} scale={[0.52, 1.32, 0.08]} gloss={0} />
                </group>
              ))}
              <group position={[-1.95, 0, -2.45]}>
                <ToonMesh geo={CYL} color="#1e293b" position={[0, 1.15, 0]} scale={[0.1, 2.3, 0.1]} gloss={0.15} />
                <ToonMesh geo={SPH} color="#fef08a" emissive="#fbbf24" emissiveIntensity={1.1} position={[0, 2.38, 0]} scale={[0.28, 0.28, 0.28]} inkScale={1.01} gloss={0} />
              </group>
              <AnimTreeProp position={[-4.5, 0, -3.5]} scale={0.95} />
              <AnimTreeProp position={[4.5, 0, -3.5]} scale={0.95} />
              <AnimTreeProp position={[0.1, 0, -5.2]} scale={1.15} />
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
