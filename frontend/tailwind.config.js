/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: 'class',
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    "./context/**/*.{js,ts,jsx,tsx,mdx}",
    "./hooks/**/*.{js,ts,jsx,tsx,mdx}"
  ],
  theme: {
    extend: {
      fontSize: {
        '2xs': ['10px', { lineHeight: '14px' }],
        'micro': ['11px', { lineHeight: '16px' }],
      },
      spacing: {
        '7.5': '30px',
      },
      colors: {
        blade: {
          base: 'var(--blade-canvas-bg)',
          surface: 'var(--blade-canvas-surface)',
          'interactive-surface': 'var(--blade-canvas-elevated)',
          border: 'var(--blade-canvas-border)',
          'high-contrast': 'var(--blade-text-primary)',
          muted: 'var(--blade-text-muted)',
          subtle: 'var(--blade-text-secondary)',
          'primary-dark': 'var(--blade-primary-dark)',
          'primary-accent': 'var(--blade-primary-accent)',
          'primary-accent-hover': 'var(--blade-primary-accent-hover)',
          'primary-subtle': 'var(--blade-primary-subtle)',
          'canvas-bg': 'var(--blade-canvas-bg)',
          'canvas-surface': 'var(--blade-canvas-surface)',
          'canvas-elevated': 'var(--blade-canvas-elevated)',
          'canvas-border': 'var(--blade-canvas-border)',
          'canvas-border-hover': 'var(--blade-canvas-border-hover)',
          'text-primary': 'var(--blade-text-primary)',
          'text-secondary': 'var(--blade-text-secondary)',
          'text-muted': 'var(--blade-text-muted)',
          'text-subtle': 'var(--blade-text-subtle)',
          error: 'var(--blade-error)',
          'error-dark': 'var(--blade-error-dark)',
          'error-subtle': 'var(--blade-error-subtle)',
          success: 'var(--blade-success)',
          'success-dark': 'var(--blade-success-dark)',
          'success-subtle': 'var(--blade-success-subtle)',
          warning: 'var(--blade-warning)',
          'warning-dark': 'var(--blade-warning-dark)',
          'warning-subtle': 'var(--blade-warning-subtle)',
          'nav-bg': 'var(--blade-nav-bg)',
          'nav-card': 'var(--blade-nav-card)',
          'nav-border': 'var(--blade-nav-border)',
          oklch: {
            bg: 'var(--blade-canvas-bg-oklch)',
            surface: 'var(--blade-canvas-surface-oklch)',
            elevated: 'var(--blade-canvas-elevated-oklch)',
            border: 'var(--blade-canvas-border-oklch)',
            accent: 'var(--blade-primary-accent-oklch)',
            text: 'var(--blade-text-primary-oklch)',
            secondary: 'var(--blade-text-secondary-oklch)',
            muted: 'var(--blade-text-muted-oklch)',
          }
        }
      },
      borderRadius: {
        'blade-sm': 'var(--blade-radius-sm)',
        'blade': 'var(--blade-radius-md)',
        'blade-lg': 'var(--blade-radius-lg)',
        'blade-xl': 'var(--blade-radius-xl)'
      },
      fontFamily: {
        sans: ['system-ui', '-apple-system', 'BlinkMacSystemFont', 'Segoe UI', 'Roboto', 'sans-serif'],
        mono: ['JetBrains Mono', 'Fira Code', 'Menlo', 'monospace']
      },
      boxShadow: {
        'blade-focus': 'var(--blade-shadow-focus)'
      },
      animation: {
        'pulse-subtle': 'pulse 2.5s cubic-bezier(0.4, 0, 0.6, 1) infinite',
        'spin-fast': 'spin 0.75s linear infinite',
        'shimmer': 'shimmer 2s infinite linear',
        'fade-in': 'fadeIn 0.25s ease-out',
        'slide-down': 'slideDown 0.3s ease-out',
        'slide-up': 'slideUp 0.5s cubic-bezier(0.32, 0.72, 0, 1)',
        'pulse-glow': 'pulseGlow 2s ease-in-out infinite'
      },
      keyframes: {
        shimmer: {
          '0%': { backgroundPosition: '-200% 0' },
          '100%': { backgroundPosition: '200% 0' }
        },
        fadeIn: {
          '0%': { opacity: '0', transform: 'scale(0.99)' },
          '100%': { opacity: '1', transform: 'scale(1)' }
        },
        slideDown: {
          '0%': { opacity: '0', transform: 'translateY(-8px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' }
        },
        slideUp: {
          '0%': { opacity: '0', transform: 'translateY(16px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' }
        },
        pulseGlow: {
          '0%, 100%': { boxShadow: '0 0 0 0 rgba(0, 82, 255, 0.4)' },
          '50%': { boxShadow: '0 0 0 8px rgba(0, 82, 255, 0)' }
        }
      },
      transitionTimingFunction: {
        'blade-spring': 'cubic-bezier(0.32, 0.72, 0, 1)',
        'blade-smooth': 'cubic-bezier(0.16, 1, 0.3, 1)'
      }
    },
  },
  plugins: [require('@tailwindcss/typography')],
}
