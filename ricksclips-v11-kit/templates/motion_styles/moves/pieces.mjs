// Bridge exposing reusable RicksClips Pieces (templates/pieces/moves/*.mjs) natively via `m:pieces/<style>`
// with story-scaled tool proportions (~0.35m handheld tools) and `hand_at` target locking (`ch.tgt`).
import { barProp, sty } from '../pieces/motion_core.mjs';
import { makeHop } from '../pieces/moves/hop_onto_box.mjs';
import { makeLaugh } from '../pieces/moves/laugh_whole_body.mjs';
import { makeHit } from '../pieces/moves/hit_on_object.mjs';
import { makeDoubleTap } from '../pieces/moves/double_tap_tool.mjs';
import { makeStroke } from '../pieces/moves/stroke_drawn_live.mjs';
import { makeGotIt } from '../pieces/moves/got_it.mjs';
import { makeToldYou } from '../pieces/moves/told_you_so.mjs';

const chalkStick = barProp(135, 14, '#f8fafc');
const inspectPointer = barProp(150, 14, '#e2b13c');
const handheldPen = barProp(110, 12, '#3b82f6');

const hitPose = makeHit({
  from: { y: 0, rot: 0, x: 0, head: 0, farAngleOff: 0 },
  takeOut: 1,
  show: 5,
  lower: 14,
  lowerEnd: 20,
  business: 22,
  counter: 26,
  strike: 31,
  strikeN: 3,
  tiptoe: 14,
  farTool: null,
  payload: null,
});

const tapPose = makeDoubleTap({
  tiptoe: 0,
  toolLen: 150,
  read: 6,
  counter: 24,
  strike1: 38,
  n1: 4,
  liftAt: 44,
  strike2: 49,
  n2: 3,
  tool: inspectPointer,
});

const strokePose = makeStroke({
  toolLen: 145,
  raise: 2,
  on: 8,
  shortBy: 45,
  strokeEnd: 46,
  landAt: 54,
  leanMax: 12,
  riseMax: 24,
  tool: chalkStick,
});

const gotItPose = makeGotIt({
  tool: handheldPen,
});

const toldYouPose = makeToldYou({
  tuck: handheldPen,
});

const hopPose = makeHop({
  tapHop: null,
  tool: null,
});

const laughPose = makeLaugh({
  hipsBack: 120,
  farTool: null,
});

export default {
  title: 'PIECES · frame-synced contact choreography',
  dur: 4.5,
  styles: [
    sty('hit', hitPose),
    sty('tap', tapPose),
    sty('stroke', strokePose),
    sty('gotit', gotItPose),
    sty('toldyou', toldYouPose),
    sty('hop', hopPose),
    sty('laugh', laughPose),
  ],
};
