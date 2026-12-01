FROM node:26-alpine

# /app must belong to the non-root user
WORKDIR /app
RUN apk add --no-cache git && chown node:node /app
USER node

# patches/ is needed by the postinstall script (patch-package)
COPY --chown=node:node package.json package-lock.json ./
COPY --chown=node:node patches ./patches
RUN npm ci

COPY --chown=node:node . .

EXPOSE 8081
EXPOSE 19000
EXPOSE 19001
EXPOSE 19002

CMD ["npx", "expo", "start", "--web", "--port", "8081"]
