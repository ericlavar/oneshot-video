import { Video } from "@remotion/media";
import React from "react";
import { AbsoluteFill, Easing, interpolate, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { clamp } from "./theme";

// Brought from oneshot-video's renderer/src/kit (MIT, Karlo Vrancic).
// One footage shot, graded, with a slow push so nothing ever sits still (a locked frame reads as a stalled player).
// src is a path in the clip's public folder; from is seconds into the source; dur is the shot's length in frames.
export const Shot: React.FC<{
  src: string;
  dur: number;
  from?: number;
  zoom?: [number, number];
  x?: [number, number]; // pan, % of the frame
  y?: [number, number];
  grade?: string; // CSS filter
  rate?: number;
  dim?: number; // extra darkening 0..1, for text over bright plates
}> = ({ src, dur, from = 0, zoom = [1.04, 1.14], x = [0, 0], y = [0, 0], grade, rate = 1, dim = 0 }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const e = Easing.out(Easing.quad)(interpolate(frame, [0, dur], [0, 1], clamp));
  const s = zoom[0] + (zoom[1] - zoom[0]) * e;
  const tx = x[0] + (x[1] - x[0]) * e;
  const ty = y[0] + (y[1] - y[0]) * e;
  return (
    <AbsoluteFill style={{ overflow: "hidden", background: "#000" }}>
      <AbsoluteFill style={{ transform: `translate(${tx}%, ${ty}%) scale(${s})`, filter: grade ?? "contrast(1.12) saturate(1.12) brightness(0.98)" }}>
        <Video src={staticFile(src)} muted trimBefore={Math.round(from * fps)} playbackRate={rate} objectFit="cover"
          style={{ width: "100%", height: "100%" }} />
      </AbsoluteFill>
      {dim > 0 && <AbsoluteFill style={{ background: `rgba(5,5,10,${dim})` }} />}
    </AbsoluteFill>
  );
};

// A whip: the picture slides in from one side with horizontal motion blur over a few frames; the cut lands on its
// first frame. `w` and `h` are its box.
export const Whip: React.FC<{ from?: "left" | "right" | "up"; frames?: number; w: number; h: number; children: React.ReactNode }> = ({
  from = "right", frames = 7, w, h, children,
}) => {
  const frame = useCurrentFrame();
  const p = interpolate(frame, [0, frames], [0, 1], { ...clamp, easing: Easing.out(Easing.cubic) });
  const d = (1 - p) * (from === "up" ? h : w) * 0.6 * (from === "left" ? -1 : 1);
  const blur = (1 - p) * 40;
  const t = from === "up" ? `translateY(${d}px)` : `translateX(${d}px)`;
  return <AbsoluteFill style={{ transform: t, filter: blur > 0.5 && from !== "up" ? `blur(${blur}px)` : undefined }}>{children}</AbsoluteFill>;
};
