import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { clamp, useTheme } from "./theme";

// A word slams in: overshoot scale, blur to sharp. `at` is a frame of the enclosing sequence. A long word near the
// frame's width needs a smaller overshoot (1.15) or its first frames run off the edges.
export const Slam: React.FC<{ text: string; size: number; at?: number; color?: string; font?: "display" | "serif"; overshoot?: number }> = ({
  text, size, at = 0, color = "#fff", font = "display", overshoot = 1.5,
}) => {
  const frame = useCurrentFrame() - at;
  const th = useTheme();
  if (frame < 0) return null;
  const display = font === "display";
  return (
    <div style={{
      transform: `scale(${interpolate(frame, [0, 5, 10], [overshoot, 0.97, 1], clamp)})`, filter: `blur(${interpolate(frame, [0, 5], [14, 0], clamp)}px)`,
      opacity: interpolate(frame, [0, 2], [0.85, 1], clamp), fontFamily: display ? th.display : th.serif, fontWeight: display ? 900 : 400,
      fontStyle: display ? "normal" : "italic", fontStretch: `${th.displayStretch}%`, fontSize: size, lineHeight: 0.9, color,
      textTransform: display ? "uppercase" : "none", letterSpacing: "-0.02em", whiteSpace: "nowrap", textShadow: "0 8px 50px rgba(0,0,0,.4)",
    }}>{text}</div>
  );
};

// A mono label with an accent chip, typed on. At least 40 px for anything shown on a big screen.
export const Label: React.FC<{ text: string; chip?: string; at?: number; size?: number }> = ({ text, chip, at = 0, size = 26 }) => {
  const frame = useCurrentFrame() - at;
  const th = useTheme();
  if (frame < 0) return null;
  const n = Math.floor(interpolate(frame, [0, Math.max(1, text.length * 0.6)], [0, text.length], clamp));
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 14, fontFamily: th.mono, fontWeight: 600, fontSize: size, letterSpacing: "0.2em", color: "rgba(255,255,255,.9)" }}>
      {chip && <span style={{ background: th.accent, color: "#fff", padding: `${size * 0.25}px ${size * 0.45}px`, letterSpacing: "0.12em" }}>{chip}</span>}
      <span>{text.slice(0, n)}{n < text.length ? "▍" : ""}</span>
    </div>
  );
};

// A dark gradient behind text so it reads on any footage.
export const Scrim: React.FC<{ side?: "left" | "bottom" | "center"; strength?: number }> = ({ side = "left", strength = 0.7 }) => {
  const bg = side === "left"
    ? `linear-gradient(90deg, rgba(0,0,0,${strength}) 0%, rgba(0,0,0,${strength * 0.5}) 45%, rgba(0,0,0,0) 75%)`
    : side === "bottom"
      ? `linear-gradient(0deg, rgba(0,0,0,${strength}) 0%, rgba(0,0,0,0) 60%)`
      : `radial-gradient(ellipse at center, rgba(0,0,0,${strength}) 0%, rgba(0,0,0,${strength * 0.3}) 60%, rgba(0,0,0,0) 100%)`;
  return <AbsoluteFill style={{ background: bg }} />;
};
