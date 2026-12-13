# DNALinux frontend

React 19 + TypeScript + Vite + Tailwind. See the repository root `README.md` for
setup and phase status.

```bash
npm install
npm run dev     # http://localhost:5173 (proxies /api and /health to Django)
npm test        # Vitest
npm run build   # tsc -b && vite build
npm run lint    # oxlint
```

The SPA never talks to Podman, Hermes, or the host filesystem directly. All data
access goes through the Django API with session cookies and CSRF.
