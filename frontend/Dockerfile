# syntax=docker/dockerfile:1
# Production frontend image for the isolated Milestone B runtime.
#
# Build-time configuration (Next.js inlines NEXT_PUBLIC_* and validates
# src/env.js during `next build`) is separated from runtime configuration,
# which Compose supplies at container start. Build values are synthetic and
# never secrets: the same image is promoted by digest.
#
# The build supplies a complete synthetic external-effects identity because
# src/lib/email/transport.ts refuses capture delivery in a production build
# without positive isolation evidence. Runtime Compose env must carry the live
# synthetic identity and the auth-only database URL.

FROM node:22-bookworm-slim AS base
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends openssl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

FROM base AS deps
ENV NEXT_TELEMETRY_DISABLED=1 \
    CHECKPOINT_DISABLE=1
COPY package.json package-lock.json ./
COPY prisma ./prisma
ENV DATABASE_URL=postgresql://build:build@127.0.0.1:5432/vividgen_build_only?schema=auth
RUN npm ci --ignore-scripts \
    && node node_modules/prisma/build/index.js generate

FROM deps AS migrate
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1 \
    CHECKPOINT_DISABLE=1
RUN mkdir -p /home/node/.cache && chown -R node:node /home/node/.cache
USER node
CMD ["node", "node_modules/prisma/build/index.js", "migrate", "deploy"]

FROM base AS builder
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    CHECKPOINT_DISABLE=1 \
    APP_ENV=staging \
    VIVIDGEN_EXTERNAL_EFFECTS_DISABLED=true \
    VIVIDGEN_SYNTHETIC_INSTANCE_ID=9e2eaf0d-6226-4a91-bcd8-e5bd17c4d0f1 \
    VIVIDGEN_EXPECTED_SYNTHETIC_INSTANCE_ID=9e2eaf0d-6226-4a91-bcd8-e5bd17c4d0f1
COPY --from=deps /app/node_modules ./node_modules
COPY . .
COPY --from=deps /app/generated ./generated
ARG NEXT_PUBLIC_SMALL_CREDIT_ID=synthetic-small-credit-pack
ARG NEXT_PUBLIC_MEDIUM_CREDIT_ID=synthetic-medium-credit-pack
ARG NEXT_PUBLIC_LARGE_CREDIT_ID=synthetic-large-credit-pack
ARG BUILD_BACKEND_API_URL=http://api:8000
ARG BUILD_BACKEND_INTERNAL_SECRET=build-only-internal-secret-not-for-any-environment
ARG BUILD_BETTER_AUTH_SECRET=build-only-better-auth-secret-not-for-any-environment
ARG BUILD_POLAR_WEBHOOK_SECRET=build-only-polar-webhook-secret
ENV NEXT_PUBLIC_SMALL_CREDIT_ID=${NEXT_PUBLIC_SMALL_CREDIT_ID} \
    NEXT_PUBLIC_MEDIUM_CREDIT_ID=${NEXT_PUBLIC_MEDIUM_CREDIT_ID} \
    NEXT_PUBLIC_LARGE_CREDIT_ID=${NEXT_PUBLIC_LARGE_CREDIT_ID} \
    DATABASE_URL=postgresql://build:build@127.0.0.1:5432/vividgen_build_only?schema=auth \
    BACKEND_API_URL=${BUILD_BACKEND_API_URL} \
    BACKEND_INTERNAL_SECRET=${BUILD_BACKEND_INTERNAL_SECRET} \
    BETTER_AUTH_SECRET=${BUILD_BETTER_AUTH_SECRET} \
    BETTER_AUTH_URL=http://127.0.0.1:3000 \
    BETTER_AUTH_TRUSTED_ORIGINS=http://127.0.0.1:3000 \
    POLAR_ACCESS_TOKEN=build-disabled \
    POLAR_WEBHOOK_SECRET=${BUILD_POLAR_WEBHOOK_SECRET} \
    EMAIL_PROVIDER=capture
RUN node node_modules/next/dist/bin/next build

FROM base AS runner
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    CHECKPOINT_DISABLE=1
RUN groupadd --system nextjs && useradd --system --gid nextjs --home-dir /app nextjs
COPY --chown=nextjs:nextjs --from=builder /app/package.json ./package.json
COPY --chown=nextjs:nextjs --from=builder /app/next.config.js ./next.config.js
COPY --chown=nextjs:nextjs --from=builder /app/node_modules ./node_modules
COPY --chown=nextjs:nextjs --from=builder /app/generated ./generated
COPY --chown=nextjs:nextjs --from=builder /app/.next ./.next
COPY --chown=nextjs:nextjs --from=builder /app/public ./public
COPY --chown=nextjs:nextjs --from=builder /app/prisma ./prisma
COPY --chown=nextjs:nextjs --from=builder /app/src/env.js ./src/env.js
# Apply ownership while copying; a recursive chown on Windows Docker is very slow.
RUN chown nextjs:nextjs /app
USER nextjs
EXPOSE 3000
CMD ["./node_modules/.bin/next", "start", "-H", "0.0.0.0", "-p", "3000"]
