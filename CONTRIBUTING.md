# Contributing to AIM-Connect

Thank you for contributing to AIM-Connect!

> ⚠️ **Project Status:** AIM-Connect is maintained by a solo developer. Please read the guidelines below so we align on design before you invest time in a large pull request.

## 1. Security Reporting 🚨

Because AIM-Connect grants **interactive OS user shell access** in Mode A (and orchestrates multi-tenant `bwrap` sandboxes in Mode B), security is our highest priority.
**If you discover a security vulnerability, PLEASE DO NOT OPEN A PUBLIC ISSUE.**
Instead, submit a private report via **[GitHub Security Advisories](https://github.com/BrianV1981/aim-connect/security/advisories/new)** (see [`SECURITY.md`](SECURITY.md) for our threat model and invariants) so we can patch and disclose responsibly.

## 2. Reporting Bugs

When opening a bug report Issue, please include:
*   **OS, Python/Node version, and Browser**
*   **Operating Mode & Deployment Method** (Mode A vs. Mode B; bare-metal `./startup.sh`, `systemd --user`, or Docker)
*   **Steps to Reproduce**
*   **Expected Behavior vs. Actual Behavior**
*   **Relevant Logs** (e.g. `journalctl --user -u aim-connect.service -n 50`, `docker logs aim-connect`, or browser console errors)

## 3. Suggesting Enhancements

Before proposing a new feature, check [`ROADMAP.md`](ROADMAP.md) and [`docs/README.md`](docs/README.md) to see what is already shipped or planned. Open an Issue to align on scope before writing a large architectural PR; small bug fixes, tests, and documentation fixes are welcome directly as PRs.

## 4. Local Development, Testing & Linting

Ensure host prerequisites (`tmux` 3.2+, `git`, `lsof`, `python3` 3.10+ with `python3-venv`, and `nodejs` 20+ with `npm`) are installed.

1. **Backend (`127.0.0.1:8000`):**
   ```bash
   cd backend
   python3 -m venv venv
   ./venv/bin/pip install -r requirements.txt -r requirements-test.txt
   ./venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000 --reload
   ```
   *(Never expose `--reload` or Vite `:5173` directly to a public tunnel; use `./startup.sh` on `:8000` for any remote test).*

2. **Frontend (`http://localhost:5173` proxying `/api` & `/ws` to `127.0.0.1:8000`):**
   ```bash
   cd frontend
   npm ci
   npm run dev
   ```

3. **Pre-PR Verification Gate (Required):**
   ```bash
   # Backend pytest suite
   cd backend && ./venv/bin/python3 -m pytest tests/ test_auth.py -q

   # Frontend unit tests, oxlint static analysis, production build, and GitHub Pages demo build
   cd ../frontend && npm test && npm run lint && npm run build && npm run build:demo
   ```
