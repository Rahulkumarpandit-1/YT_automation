import {TOTAL, shotAt} from '../../engine/core/clock';
import {autoGaze} from '../../engine/core/staging';
import {PersonP, seq} from '../../engine/chars/rig';
import type {CarP, MeterP, Things} from '../../engine/kits/downtown/street';
import type {CartP} from '../../engine/kits/grocery/store';
export {TOTAL, shotAt};
export type Stage = {people: PersonP[]; carts: CartP[]; extra: string[]; cars: CarP[]; meters: MeterP[]; things: Things; clock: number; nStoryCars: number};

export function stage(f: number): Stage {
  const s = shotAt(f), lf = s.lf, P: PersonP[] = [], K: CarP[] = [], Mt: MeterP[] = [];
  const C: CartP[] = [];
  K.push({p: [6.75, 0, 9.45], ry: Math.PI, col: '#1e3a5f'}, {p: [-6.75, 0, 9.45], ry: Math.PI, col: '#7f1d1d'});
  switch (s.name) {
    case 'hook':
      P.push({who: 'youngman', p: [-0.55, 0, 7.6], ...seq(lf, [[0, 'idle', 'smug'], [25, 'present', 'proud']]), gaze: 'cam'});
      C.push({p: [0.55, 0, 7.6], ry: -0.4});
      break;
    case 'enter':
      P.push({who: 'youngman', p: [-0.45, 0, 6.4], ...seq(lf, [[0, 'walk', 'happy'], [40, 'present', 'grin']]), gaze: 'cam'});
      P.push({who: 'grandma', p: [0.95, 0, 6.2], act: 'idle', expr: 'smug'});
      C.push({p: [0.35, 0, 6.6], ry: 0.1});
      break;
    case 'twist':
      P.push({who: 'youngman', p: [-0.45, 0, 6.8], ...seq(lf, [[0, 'idle', 'smug'], [18, 'present', 'proud']]), gaze: 'cam'});
      P.push({who: 'grandma', p: [0.95, 0, 6.4], act: 'present', expr: 'smug'});
      break;
    case 'loop':
      P.push({who: 'youngman', p: [-0.35, 0, 7.4], ...seq(lf, [[0, 'idle', 'smug'], [20, 'present', 'proud']]), gaze: 'cam'});
      break;
  }
  autoGaze(P, Mt);
  return {people: P, carts: C, extra: [], cars: K, meters: Mt, things: {}, clock: 2.78 + f / 30 / 120, nStoryCars: K.length};
}
