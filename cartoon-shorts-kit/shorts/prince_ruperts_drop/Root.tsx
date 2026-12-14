import React from "react";
import { Composition } from "remotion";
import { PrinceRupert } from "./PrinceRupert";
import { FRAMES, FPS, WIDTH, HEIGHT } from "./layout";

export const Root: React.FC = () => (
  <>
    <Composition id="PrinceRupert" component={PrinceRupert} durationInFrames={FRAMES} fps={FPS} width={WIDTH} height={HEIGHT} defaultProps={{ skeleton: false, captions: true }} />
    <Composition id="PrinceRupertNoCaptions" component={PrinceRupert} durationInFrames={FRAMES} fps={FPS} width={WIDTH} height={HEIGHT} defaultProps={{ skeleton: false, captions: false }} />
    <Composition id="PrinceRupertSkeleton" component={PrinceRupert} durationInFrames={FRAMES} fps={FPS} width={WIDTH} height={HEIGHT} defaultProps={{ skeleton: true, captions: true }} />
  </>
);
