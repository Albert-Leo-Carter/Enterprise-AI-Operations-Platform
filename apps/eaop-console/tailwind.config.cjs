/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ['./index.html', './src/**/*.{vue,ts,tsx}'],
  corePlugins: {
    // Prevent Tailwind CSS preflight from conflicting with Element Plus dark styling
    preflight: false,
  },
  theme: {
    extend: {
      colors: {
        eaop: {
          void: '#030712',
          base: '#060d1f',
          elevated: '#0b152c',
          primary: '#38bdf8',
          strong: '#2563eb',
          cyan: '#22d3ee',
          violet: '#8b5cf6',
        },
      },
      fontFamily: {
        sans: ['Inter', 'Plus Jakarta Sans', 'PingFang SC', 'Microsoft YaHei', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'ui-monospace', 'SFMono-Regular', 'Consolas', 'monospace'],
      },
    },
  },
  plugins: [],
}
