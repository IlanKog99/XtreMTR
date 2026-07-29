// Applies a theme as CSS custom properties on :root and the layout as a class
// on the root element. The 14 palette keys are themeable chrome; the three
// semantic colours (warn/bad/good) come fixed from the theme's variant and
// never change what the numbers mean.

const SEMANTIC = ["warn", "bad", "good"];
const LAYOUTS = ["full-bleed", "boxed-card", "sidebar"];

export function applyTheme(theme) {
  if (!theme) return;
  const root = document.documentElement;
  for (const [key, value] of Object.entries(theme.colors)) {
    root.style.setProperty(`--${key}`, value);
  }
  for (const key of SEMANTIC) {
    root.style.setProperty(`--sem-${key}`, theme.semantic[key]);
  }
  // Text that stays legible on the amber pause button, per variant. The theme's
  // --warning ranges from bright amber (dark) to dark brown (light), so a single
  // constant foreground would fail on one of them.
  root.style.setProperty(
    "--on-warning",
    theme.variant === "light" ? "#ffffff" : "#241a00",
  );
}

export function applyLayout(layout) {
  const key = LAYOUTS.includes(layout) ? layout : "full-bleed";
  const root = document.documentElement;
  for (const l of LAYOUTS) root.classList.toggle(`layout-${l}`, l === key);
}
