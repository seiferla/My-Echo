FROM node:26-alpine

# /app must belong to the non-root user
WORKDIR /app
RUN apk add --no-cache git && chown node:node /app
USER node

# Install without dependency lifecycle scripts (supply-chain hardening).
# The only scripts in the lockfile (@parcel/watcher, fsevents, unrs-resolver)
# are not needed for the Expo web dev server. Our own postinstall
# (patch-package) is run explicitly instead.
COPY --chown=node:node package.json package-lock.json ./
COPY --chown=node:node patches ./patches
RUN npm ci --ignore-scripts && npx --ignore-scripts patch-package

# Copy only what the Expo app needs (no tests, no secrets)
COPY --chown=node:node app.json tsconfig.json ./
COPY --chown=node:node app ./app
COPY --chown=node:node assets ./assets
COPY --chown=node:node components ./components
COPY --chown=node:node context ./context
COPY --chown=node:node hooks ./hooks
COPY --chown=node:node plugins ./plugins
COPY --chown=node:node utils ./utils

EXPOSE 8081
EXPOSE 19000
EXPOSE 19001
EXPOSE 19002

CMD ["npx", "expo", "start", "--web", "--port", "8081"]
