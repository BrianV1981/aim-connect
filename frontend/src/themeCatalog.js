// AIM-Connect Emerald Matrix Color Theme Catalog (6 semantic themes, #256, #426)
// Synced with aim-grammar's Cyber Amethyst (cyber) & Tactical Amber (amber) themes.

export const COLOR_THEMES = [
  {
    id: 'emerald',
    name: 'Emerald Matrix',
    tagline: 'Black with neon green (default)',
    bg: '#050505',
    accent: '#00FFA3',
    secondary: '#00B8FF',
    metaColor: '#050505',
    isLight: false,
    commandLabel: 'UI Scheme // Emerald Matrix (Default)',
    commandKeywords: 'theme emerald matrix mint obsidian dark',
    commandBadge: '#00FFA3',
    xterm: { background: '#040505', foreground: '#f3f4f6', cursor: '#00ffa3' },
  },
  {
    id: 'oled',
    name: 'Pure OLED Black',
    tagline: 'True black; saves battery on OLED phones',
    bg: '#000000',
    accent: '#00FFA3',
    secondary: '#00B8FF',
    metaColor: '#000000',
    isLight: false,
    commandLabel: 'UI Scheme // Pure OLED Black',
    commandKeywords: 'theme oled black contrast',
    commandBadge: '#000000',
    xterm: { background: '#000000', foreground: '#ffffff', cursor: '#00ffa3' },
  },
  {
    id: 'light',
    name: 'Daylight Crisp',
    tagline: 'Light background for bright rooms',
    bg: '#f8fafc',
    accent: '#047857',
    secondary: '#0369A1',
    metaColor: '#f8fafc',
    isLight: true,
    commandLabel: 'UI Scheme // Daylight Crisp',
    commandKeywords: 'theme light white day outdoor',
    commandBadge: '#F8FAFC',
    xterm: { background: '#ffffff', foreground: '#09090b', cursor: '#047857' },
  },
  {
    id: 'navy',
    name: 'Classic AIM Navy',
    tagline: 'Dark navy with orange accents',
    bg: '#050a14',
    accent: '#ff5722',
    secondary: '#38bdf8',
    metaColor: '#050a14',
    isLight: false,
    commandLabel: 'UI Scheme // Classic AIM Navy',
    commandKeywords: 'theme classic aim navy orange',
    commandBadge: '#050A14',
    xterm: { background: '#081122', foreground: '#e2e8f0', cursor: '#ff5722' },
  },
  {
    id: 'cyber',
    name: 'Cyber Amethyst',
    tagline: 'Midnight violet with neon amethyst & cyan',
    bg: '#07050f',
    accent: '#a855f7',
    secondary: '#22d3ee',
    metaColor: '#07050f',
    isLight: false,
    commandLabel: 'UI Scheme // Cyber Amethyst',
    commandKeywords: 'theme cyber amethyst violet purple neon cyan',
    commandBadge: '#A855F7',
    xterm: { background: '#07050f', foreground: '#f5f3ff', cursor: '#a855f7' },
  },
  {
    id: 'amber',
    name: 'Tactical Amber',
    tagline: 'Phosphor obsidian with warm terminal gold',
    bg: '#090704',
    accent: '#f59e0b',
    secondary: '#38bdf8',
    metaColor: '#090704',
    isLight: false,
    commandLabel: 'UI Scheme // Tactical Amber',
    commandKeywords: 'theme tactical amber gold phosphor retro warm',
    commandBadge: '#F59E0B',
    xterm: { background: '#090704', foreground: '#fef3c7', cursor: '#f59e0b' },
  },
];

export const VALID_UI_THEMES = COLOR_THEMES.map((t) => t.id);

export const THEME_META_COLORS = Object.fromEntries(
  COLOR_THEMES.map((t) => [t.id, t.metaColor])
);

const THEME_BY_ID = new Map(COLOR_THEMES.map((t) => [t.id, t]));

export function normalizeUiTheme(rawTheme) {
  const key = String(rawTheme || '').trim().toLowerCase();
  return THEME_BY_ID.has(key) ? key : 'emerald';
}

export function resolveXtermPalette(uiTheme, termPalette) {
  if (termPalette === 'hacker') {
    return { background: '#000000', foreground: '#22c55e', cursor: '#00ffa3' };
  }
  if (termPalette === 'high-contrast' || termPalette === 'contrast') {
    return { background: '#000000', foreground: '#ffffff', cursor: '#ffffff' };
  }
  if (termPalette === 'standard') {
    return { background: '#0B162C', foreground: '#e2e8f0', cursor: '#ff5722' };
  }
  const spec = THEME_BY_ID.get(normalizeUiTheme(uiTheme));
  return spec ? { ...spec.xterm } : { background: '#040505', foreground: '#f3f4f6', cursor: '#00ffa3' };
}
