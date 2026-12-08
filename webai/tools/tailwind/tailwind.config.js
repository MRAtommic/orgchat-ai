// ชุดสีกลางของ OrgChat (ธีม clean-ui): เทากลาง 1 ชุด + น้ำเงิน เขียว เหลือง แดง
// ชื่อสีอื่นที่ยังอยู่ในโค้ด (indigo, purple, teal, ...) ชี้มาที่ 5 ชุดนี้ จึงไม่มีสีหลุดชุด
// Build:  see tools/tailwind/README.md
const brand = { 50: '#eff4fe', 100: '#e0eafd', 200: '#bfd3fb', 300: '#8ab4ff', 400: '#60a5fa', 500: '#3b82f6', 600: '#2563eb', 700: '#1d4ed8', 800: '#1e40af', 900: '#22304d', 950: '#1a2336' };
const surface = { 50: '#f5f6f8', 100: '#eef0f4', 200: '#dfe2e8', 300: '#c5cad4', 400: '#a9b0bd', 500: '#586071', 600: '#454c5a', 700: '#2e333c', 750: '#292d36', 800: '#242831', 850: '#1e2229', 900: '#191c22', 950: '#101216' };
const emerald = { 50: '#ecfdf5', 100: '#d1fae5', 200: '#a7f3d0', 300: '#6ee7b7', 400: '#34d399', 500: '#10b981', 600: '#059669', 700: '#047857', 800: '#065f46', 900: '#064e3b', 950: '#022c22' };
const amber = { 50: '#fffbeb', 100: '#fef3c7', 200: '#fde68a', 300: '#fcd34d', 400: '#fbbf24', 500: '#f59e0b', 600: '#d97706', 700: '#b45309', 800: '#92400e', 900: '#78350f', 950: '#451a03' };
const red = { 50: '#fef2f2', 100: '#fee2e2', 200: '#fecaca', 300: '#fca5a5', 400: '#f87171', 500: '#ef4444', 600: '#dc2626', 700: '#b91c1c', 800: '#991b1b', 900: '#7f1d1d', 950: '#450a0a' };

module.exports = {
  darkMode: 'class',
  content: [
    '../../templates/index.html',
    '../../static/js/**/*.js',
  ],
  // classes assembled at runtime (e.g. `bg-${c}-500`) cannot be detected by scanning; add them here if any show up unstyled
  safelist: ['text-amber-500', 'text-rose-600', 'text-emerald-600', 'text-blue-600'],
  theme: {
    extend: {
      colors: {
        brand, blue: brand, indigo: brand, violet: brand, purple: brand, fuchsia: brand, sky: brand, cyan: brand,
        surface, slate: surface, gray: surface, zinc: surface,
        green: emerald, teal: emerald,
        rose: red, pink: red,
        orange: amber, yellow: amber,
      },
      fontFamily: { sans: ['Prompt', 'Anuphan', 'IBM Plex Sans Thai', 'Inter', 'sans-serif'] },
      fontSize: { xs: ['0.8125rem', '1.25rem'] },
      fontWeight: { bold: '600', extrabold: '600', black: '600' },
      letterSpacing: { tighter: '0', tight: '0', wide: '0', wider: '0', widest: '0' },
      boxShadow: {
        sm: 'none', DEFAULT: 'none', md: 'none', inner: 'none',
        lg: '0 2px 8px rgba(0, 0, 0, .12)', xl: '0 2px 8px rgba(0, 0, 0, .12)', '2xl': '0 4px 16px rgba(0, 0, 0, .16)',
      },
    },
  },
};
