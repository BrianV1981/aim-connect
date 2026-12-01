# AIM-Connect Frontend

React 19 + Vite + `xterm.js` + locally bundled `monaco-editor` Web UI for [AIM-Connect](../README.md).

## Commands

```bash
npm ci               # install exact dependencies from package-lock.json
npm run dev          # start Vite dev server (:5173), proxying /api and /ws to http://127.0.0.1:8000
npm test             # run frontend unit tests (node --test)
npm run lint         # run oxlint static checks
npm run build        # compile production SPA bundle into dist/ (served by FastAPI :8000)
npm run build:demo   # compile standalone interactive showcase into ../docs/demo/
npm run preview      # locally preview production dist/ build
```

> **Development Note:** `npm run dev` requires the FastAPI backend to be running locally on `127.0.0.1:8000` (`cd ../backend && ./venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000 --reload`) so Vite can proxy `/api/*` and WebSocket `/ws` traffic. Never expose Vite `:5173` directly to a public tunnel; always build (`npm run build`) and serve from FastAPI `:8000` (`../startup.sh`) so Content-Security-Policy and auth middleware apply.
