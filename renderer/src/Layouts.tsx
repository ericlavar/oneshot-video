import React from "react";
import { AbsoluteFill, staticFile } from "remotion";
import { Video } from "@remotion/media";

// The layouts `split` and `strip` (cutroom/layouts.py). render.py makes a plate for each part, cut from a fixed
// rectangle of the recording at the part's own size. It gives each part's box in the frame as [x, y, w, h].
type Box = [number, number, number, number];

// split: the face box on one part and the game on the other, the captions on the seam between them.
export type SplitProps = { faceOn: "top" | "bottom"; seam: number; face: { src: string; box: Box }; game: { src: string; box: Box } };
// strip: the recording's whole picture under the strip that holds the layer; the picture is the clip's plate.
export type StripProps = { box: Box };

const Part: React.FC<{ src: string; box: Box }> = ({ src, box: [x, y, w, h] }) => (
  <div style={{ position: "absolute", left: x, top: y, width: w, height: h, overflow: "hidden" }}>
    <Video src={staticFile(src)} muted style={{ width: w, height: h }} />
  </div>
);

export const Split: React.FC<SplitProps> = ({ face, game }) => (
  <AbsoluteFill>
    <Part {...game} />
    <Part {...face} />
  </AbsoluteFill>
);

export const Strip: React.FC<StripProps & { src: string }> = ({ box, src }) => (
  <AbsoluteFill>
    <Part src={src} box={box} />
  </AbsoluteFill>
);
