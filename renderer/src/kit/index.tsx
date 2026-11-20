import React from "react";
import { AbsoluteFill, Sequence, useCurrentFrame, useVideoConfig } from "remotion";
import { OWN } from "cutroom-components";
import { Palette } from "../theme";
import { Burst, ShoutWord } from "./Build";
import { Board, planFromLocks } from "./FlapBoard";
import { RouteMap } from "./RouteMap";
import { Shot } from "./Shot";
import { Scrim, Slam } from "./Type";
import { kitTheme, ThemeContext } from "./theme";

// The kit's components as a plan names them (cutroom/plan.py KIT holds the props of each), registered beside the
// graphics that exist: an overlay's `type` or a cutaway's `graphic`. Every time in their props is a time reference of
// the plan, which render.py resolves to edit seconds; here each becomes the component's own frames or seconds from
// the start of its overlay or cutaway (t0). A component of the project's own (the plan's `components`, a file in the
// project's folder) is drawn the same way, with its props and w, h, palette, t0, dur and vertical.
export const KIT = ["Slam", "ShoutWord", "Burst", "Board", "RouteMap", "Shot", "Scrim"];

export const isKit = (name: string) => KIT.includes(name) || name in OWN;

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Props = Record<string, any>;

const Centred: React.FC<{ y: number; children: React.ReactNode }> = ({ y, children }) => (
  <AbsoluteFill>
    <div style={{ position: "absolute", left: "50%", top: `${y * 100}%`, transform: "translate(-50%, -50%)" }}>{children}</div>
  </AbsoluteFill>
);

const Drawn: React.FC<{ name: string; p: Props; w: number; h: number; t0: number; dur: number; palette: Palette; vertical: boolean }> = ({
  name, p, w, h, t0, dur, palette, vertical,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const frames = (t: number | undefined, d: number) => (typeof t === "number" ? Math.round((t - t0) * fps) : d);
  const seconds = (t: number | undefined, d: number) => (typeof t === "number" ? t - t0 : d);
  const short = Math.min(w, h);
  switch (name) {
    case "Slam":
      return (
        <Centred y={p.y ?? 0.5}>
          <Slam text={p.text} size={p.size ?? Math.round(short * 0.2)} at={frames(p.at, 0)} color={p.color} font={p.font} overshoot={p.overshoot} />
        </Centred>
      );
    case "ShoutWord":
      return <ShoutWord text={p.text} size={p.size ?? Math.round(short * 0.16)} at={seconds(p.at, 0)} until={seconds(p.until, dur / fps)}
        hot={p.hot} bottom={p.bottom ?? Math.round(h * 0.4)} />;
    case "Burst":
      return (
        <Sequence from={frames(p.at, 0)} layout="none">
          <Burst w={w} h={h} count={p.count} colors={p.colors} frames={p.frames} origin={p.origin} />
        </Sequence>
      );
    case "Board": {
      const word = String(p.word).toUpperCase();
      const n = word.length;
      const land = frames(p.land, Math.min(dur - 1, Math.round(fps)));
      const locks = word.split("").map((_, i) => land - (n - 1 - i) * 3);
      const plans = planFromLocks(word, locks, [0, Math.max(4, land - 3 * n - 4)]);
      const cell = p.cell ?? Math.round(Math.min((w * 0.8) / n, 160));
      return (
        <Centred y={p.y ?? 0.5}>
          <Board frame={frame} word={word} plans={plans} w={cell} label={p.label ?? ""} sub={p.sub} />
        </Centred>
      );
    }
    case "RouteMap":
      return <RouteMap paths={p.paths ?? {}} from={p.from} to={p.to} highlight={p.highlight} hideTo={p.hideTo} overview={p.overview}
        timing={p.timing} arcLift={p.arcLift} diveScale={p.diveScale} chip={p.chip} caption={p.caption} ground={p.ground} w={w} h={h} />;
    case "Shot":
      return <Shot src={p.src} dur={dur} from={p.in} zoom={p.zoom} x={p.x} y={p.y} grade={p.grade} rate={p.rate} dim={p.dim} />;
    case "Scrim":
      return <Scrim side={p.side} strength={p.strength} />;
    default: {
      const Own = OWN[name];
      return Own ? <Own {...p} w={w} h={h} palette={palette} t0={t0} dur={dur} vertical={vertical} /> : null;
    }
  }
};

// One kit component (or one of the project's own) in a box of w by h, from edit second t0 for dur frames.
export const KitView: React.FC<{ name: string; props?: Props; w: number; h: number; t0: number; dur: number; palette: Palette; vertical: boolean }> = ({
  name, props, w, h, t0, dur, palette, vertical,
}) => (
  <ThemeContext.Provider value={kitTheme(palette)}>
    <AbsoluteFill style={{ width: w, height: h }}>
      <Drawn name={name} p={props ?? {}} w={w} h={h} t0={t0} dur={dur} palette={palette} vertical={vertical} />
    </AbsoluteFill>
  </ThemeContext.Provider>
);
