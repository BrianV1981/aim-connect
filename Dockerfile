# ===========================================
# Stage 1: Build Frontend (Debian Bookworm ABI match)
# ===========================================
FROM node:20-bookworm-slim AS frontend-build

WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ===========================================
# Stage 2: Production & Developer CLI Runtime
# ===========================================
FROM python:3.11-slim

# Install developer & terminal runtime tools so agent CLIs (npm/pip/binary) work inside the container (#338)
RUN apt-get update && apt-get install -y --no-install-recommends \
    tmux \
    git \
    ripgrep \
    jq \
    openssh-client \
    ca-certificates \
    curl \
    lsof \
    procps \
    && rm -rf /var/lib/apt/lists/*

# Copy Node.js 20 + npm/npx from Stage 1 (matching Debian Bookworm glibc)
COPY --from=frontend-build /usr/local/bin/node /usr/local/bin/node
COPY --from=frontend-build /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && \
    ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

WORKDIR /app

# Install Python dependencies
COPY backend/requirements.txt backend/
RUN pip install --no-cache-dir -r backend/requirements.txt

# Copy backend source and helper scripts
COPY backend/ backend/
COPY startup.sh ./
COPY scripts/ scripts/

# Copy built frontend from stage 1
COPY --from=frontend-build /build/frontend/dist frontend/dist

# Create workspace, persistent auth state, and user-installed CLI tools directories
RUN mkdir -p workspace auth_data .local/bin && chmod 700 auth_data

# Create non-root user and set ownership
RUN groupadd --system appuser && \
    useradd --system --gid appuser --home-dir /app --shell /bin/bash appuser && \
    chown -R appuser:appuser /app

USER appuser
ENV AIM_AUTH_DIR=/app/auth_data \
    AIM_PRINT_BOOTSTRAP_CREDS=1 \
    NPM_CONFIG_PREFIX=/app/.local \
    PATH="/app/.local/bin:${PATH}"

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8000/api/health || exit 1

CMD ["/bin/bash", "./startup.sh", "--foreground"]
