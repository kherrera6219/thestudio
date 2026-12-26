FROM node:26.15.1-alpine3.24@sha256:dd6f241b9c59c6b93629e3b597f4581a834bce342b9834a68cd6cb264abe113f AS deps
WORKDIR /app
COPY package.json package-lock.json* .npmrc ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi

FROM node:26.15.1-alpine3.24@sha256:dd6f241b9c59c6b93629e3b597f4581a834bce342b9834a68cd6cb264abe113f AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
ENV NEXT_BUILD_TARGET=docker
RUN npm run build
# The build and test tools stay behind, and so does the build's cache.
RUN npm prune --omit=dev --ignore-scripts && rm -rf .next/cache

FROM node:26.15.1-alpine3.24@sha256:dd6f241b9c59c6b93629e3b597f4581a834bce342b9834a68cd6cb264abe113f AS runner
WORKDIR /app
ENV NODE_ENV=production
ENV NEXT_BUILD_TARGET=docker
# All fixes of the base system (the image scan blocks on any that is missing), and no package
# manager: npm brings packages of its own that would need fixing too.
RUN apk upgrade --no-cache \
    && rm -rf /usr/local/lib/node_modules /usr/local/bin/npm /usr/local/bin/npx \
       /usr/local/bin/corepack /usr/local/bin/yarn /usr/local/bin/yarnpkg /opt/yarn-*
COPY --from=builder /app/.next ./.next
COPY --from=builder /app/public ./public
COPY --from=builder /app/package.json ./package.json
COPY --from=builder /app/node_modules ./node_modules
# The vault volume mounts here; a new volume takes its owner from the image, and a
# folder that only the mount creates belongs to root, so keys could not be saved.
RUN mkdir -p /home/node/.thefactory && chown node:node /home/node/.thefactory
USER node
EXPOSE 3000
# Last, so a new commit does not rebuild the layers above.
ARG APP_VERSION=unknown
ARG APP_COMMIT=unknown
ENV APP_COMMIT=${APP_COMMIT}
LABEL org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.revision="${APP_COMMIT}"
CMD ["node", "node_modules/next/dist/bin/next", "start"]
