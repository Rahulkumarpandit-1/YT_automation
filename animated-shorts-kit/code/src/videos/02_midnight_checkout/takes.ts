import {K, type Take, type Kick, type Whip, type Flash, type Props} from '../../engine/camera/takes_api';
import {SHOT_REAL as R} from './timeline';

export const PROPS: Props = {};
export const TAKES: Take[] = [
  {
    name: 'hook',
    why: '2:47 AM outside the lit grocery store, push in on him',
    keys: [K(R.hook, 'youngman', 'MS', 18, 6, 42, {push: 1.07})],
  },
  {
    name: 'enter',
    why: 'stepping in with the cart, shopkeeper watching',
    keys: [K(R.enter, ['youngman', 'grandma'], 'FS', -14, 5, 44, {push: 1.06})],
  },
  {
    name: 'twist',
    why: 'shocked realization at the exit',
    keys: [K(R.twist, 'youngman', 'MCU', -16, 3, 38, {push: 1.08})],
  },
  {
    name: 'loop',
    why: 'chilling final realization',
    keys: [K(R.loop, 'youngman', 'CU', 10, 2, 36, {push: 1.06})],
  },
];
export const KICKS: Kick[] = [];
export const WHIPS: Whip[] = [];
export const FLASHES: Flash[] = [];
