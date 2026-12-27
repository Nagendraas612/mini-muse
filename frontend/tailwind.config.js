export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        ground: '#131722',
        panel: '#1b2130',
        line: '#2c3449',
        ink: '#e6e9f0',
        muted: '#919ab0',
        accent: '#8ea2ff',
        hold: '#f2b84b',
        allow: '#5fbf8f',
        deny: '#e8746c',
      },
      fontFamily: {
        sans: ['"Segoe UI Variable Text"', '"Segoe UI"', 'system-ui', 'sans-serif'],
        mono: ['"Cascadia Code"', 'Consolas', 'ui-monospace', 'monospace'],
      },
    },
  },
  plugins: [],
}
