import React from "react";
import { FONT, Palette } from "../theme";

// The kit of motion components, brought from oneshot-video's renderer/src/kit (MIT, Karlo Vrancic). Each component
// reads its look from the theme the clip's palette gives (kitTheme), so a kit component in a plan wears the plan's
// palette like every other graphic.
export type KitTheme = {
  accent: string; // the brand colour: spend it on the opening and the payoff, not in between
  accent2: string; // a second colour for bursts
  ink: string; // near-black ground
  paper: string; // near-white
  display: string; // heavy display face (uppercase titles, slams)
  displayStretch: number; // font-stretch % for a variable width axis (100 if the face has none)
  serif: string;
  mono: string; // labels, boards, data
};

export const kitTheme = (pal: Palette): KitTheme => ({
  accent: pal.accent,
  accent2: pal.paper,
  ink: pal.ground,
  paper: pal.paper,
  display: FONT.sans,
  displayStretch: 100,
  serif: FONT.serif,
  mono: FONT.mono,
});

export const ThemeContext = React.createContext<KitTheme>({
  accent: "#FF7A4D", accent2: "#F4F1EA", ink: "#111111", paper: "#F4F1EA",
  display: FONT.sans, displayStretch: 100, serif: FONT.serif, mono: FONT.mono,
});
export const useTheme = () => React.useContext(ThemeContext);

export const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
