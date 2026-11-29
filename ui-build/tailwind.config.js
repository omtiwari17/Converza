const daisyui = require('daisyui');

/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ['../templates/**/*.html'],
  theme: {
    extend: {
      fontFamily: {
        sans: [
          'ui-sans-serif',
          'system-ui',
          '-apple-system',
          '"Segoe UI"',
          'Roboto',
          'sans-serif',
        ],
        mono: ['ui-monospace', '"SF Mono"', 'Menlo', 'monospace'],
      },
    },
  },
  plugins: [daisyui],
  daisyui: {
    themes: [
      {
        'converza-light': {
          'color-scheme': 'light',
          primary: '#e8590c',
          'primary-content': '#1c1a17',
          'base-100': '#f4f1ea',
          'base-200': '#fffdf8',
          'base-300': '#1c1a17',
          'base-content': '#1c1a17',
          success: '#1f7a4d',
          'success-content': '#fffdf8',
          error: '#c2362f',
          'error-content': '#fffdf8',
          warning: '#c98a00',
          'warning-content': '#1c1a17',
          '--rounded-box': '0.625rem',
          '--rounded-btn': '0.5rem',
          '--rounded-badge': '0.25rem',
          '--border-btn': '2px',
          '--btn-focus-scale': '1',
          '--animation-btn': '0s',
        },
      },
      {
        'converza-dark': {
          'color-scheme': 'dark',
          primary: '#ff7a2f',
          'primary-content': '#1c1a17',
          'base-100': '#161513',
          'base-200': '#1f1d1a',
          'base-300': '#4a453e',
          'base-content': '#f1ece3',
          success: '#4cc38a',
          'success-content': '#161513',
          error: '#ff6b63',
          'error-content': '#161513',
          warning: '#f0b429',
          'warning-content': '#161513',
          '--rounded-box': '0.625rem',
          '--rounded-btn': '0.5rem',
          '--rounded-badge': '0.25rem',
          '--border-btn': '2px',
          '--btn-focus-scale': '1',
          '--animation-btn': '0s',
        },
      },
    ],
    darkTheme: 'converza-dark',
    logs: false,
  },
};
