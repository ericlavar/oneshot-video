import React from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { clamp, useTheme } from "./theme";

// One shouted or sung word at a time, low in the box (over torsos, never faces), each one bigger than the last; hot
// grows a glow up to the hit. at / until: seconds from the start of the enclosing sequence.
export const ShoutWord: React.FC<{ text: string; at: number; until: number; size: number; hot?: boolean; bottom?: number }> = ({
  text, at, until, size, hot, bottom = 96,
}) => {
  const frame = useCurrentFrame();
  const th = useTheme();
  const { fps } = useVideoConfig();
  const a = Math.round(at * fps), b = Math.round(until * fps);
  if (frame < a || frame >= b) return null;
  const k = frame - a;
  const grow = hot ? interpolate(frame, [a, b], [0, 1], clamp) : 0;
  const s = interpolate(k, [0, 4, 8], [1.6, 0.95, 1], clamp) * (1 + 0.16 * grow);
  return (
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "flex-end", paddingBottom: bottom }}>
      <div style={{ transform: `scale(${s})`, transformOrigin: "50% 100%", filter: `blur(${interpolate(k, [0, 4], [12, 0], clamp)}px)`,
        fontFamily: th.display, fontWeight: 900, fontStretch: `${th.displayStretch}%`, fontSize: size, lineHeight: 1, color: "#fff",
        textTransform: "uppercase", whiteSpace: "nowrap", textShadow: `0 8px 40px rgba(0,0,0,.7), 0 0 ${90 * grow}px ${th.accent}` }}>{text}</div>
    </AbsoluteFill>
  );
};

// Squares flying out from behind the hero word on the impact frame (put it under the word, so the word is readable on
// the frame after the hit; a covering wipe would hide it). It flies across its box, w by h.
export const Burst: React.FC<{ w: number; h: number; count?: number; colors?: [string, string]; frames?: number; origin?: [number, number] }> = ({
  w, h, count = 46, colors, frames = 18, origin,
}) => {
  const frame = useCurrentFrame();
  const th = useTheme();
  if (frame > frames) return null;
  const [ox, oy] = origin ?? [w / 2, h / 2];
  const [c0, c1] = colors ?? [th.accent, th.accent2];
  const p = interpolate(frame, [1, frames - 2], [0, 1], { ...clamp, easing: Easing.out(Easing.cubic) });
  const o = interpolate(frame, [1, 3, frames - 6, frames], [0, 1, 1, 0], clamp);
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {Array.from({ length: count }, (_, i) => {
        const ang = (i / count) * Math.PI * 2 + (i % 3) * 0.37;
        const r = 60 + p * w * 0.65 * (0.75 + ((i * 37) % 10) / 10);
        const size = 70 + ((i * 13) % 5) * 22;
        return <div key={i} style={{ position: "absolute", left: ox + Math.cos(ang) * r - size / 2, top: oy + Math.sin(ang) * r * 0.62 - size / 2,
          width: size, height: size, background: i % 2 ? c1 : c0, opacity: o, transform: `rotate(${p * (i % 2 ? 140 : -140)}deg)` }} />;
      })}
    </AbsoluteFill>
  );
};
