/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{vue,js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: '#f5f5f3',
        ink: '#111111',
        muted: '#6b6b6b',
        line: '#dfdfdb',
        accent: '#4f6bff',
        accentSoft: '#eef1ff',
      },
      fontFamily: {
        sans: [
          '"SF Pro Display"',
          '"SF Pro Text"',
          '"Helvetica Neue"',
          'Helvetica',
          'Arial',
          'sans-serif',
        ],
      },
      fontWeight: {
        hairline: '200',
        slim: '300',
      },
      boxShadow: {
        soft: '0 20px 50px -28px rgba(17, 17, 17, 0.18)',
        mist: '0 12px 30px -22px rgba(17, 17, 17, 0.16)',
      },
      borderRadius: {
        shell: '28px',
      },
      letterSpacing: {
        calm: '-0.03em',
      },
    },
  },
  plugins: [],
}
