/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: '#0B1A2B',
        navy: {
          50: '#F1F5FA',
          100: '#DFE8F3',
          200: '#BFD0E6',
          300: '#93AECF',
          400: '#5F86B3',
          500: '#3A6596',
          600: '#274D7A',
          700: '#1A3A60',
          800: '#122B4A',
          900: '#0B1A2B',
          950: '#07111D',
        },
        canvas: '#F3F4F0',
        line: '#E2E4DE',
        paper: '#FBFBF8',
      },
      fontFamily: {
        sans: ['Inter', 'ui-sans-serif', 'system-ui', '-apple-system', 'Segoe UI', 'sans-serif'],
        display: ['Georgia', 'Cambria', 'Times New Roman', 'serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
      },
      boxShadow: {
        card: '0 1px 2px rgba(11, 26, 43, 0.04), 0 1px 1px rgba(11, 26, 43, 0.02)',
        lift: '0 10px 30px -12px rgba(11, 26, 43, 0.25)',
      },
    },
  },
  plugins: [],
}
