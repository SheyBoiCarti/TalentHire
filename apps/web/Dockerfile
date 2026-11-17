FROM node:22-bookworm-slim@sha256:e9f565d32859f0cbfb52125eafe8be39390f24dac302dc3cdf566e8ba3ab21ee
ENV NEXT_TELEMETRY_DISABLED=1
RUN mkdir -p /workspace/apps/web /workspace/packages/api-types && chown -R node:node /workspace
WORKDIR /workspace/apps/web
USER node
COPY --chown=node:node apps/web/package.json apps/web/package-lock.json ./
RUN npm ci && npm cache clean --force
COPY --chown=node:node apps/web ./
COPY --chown=node:node packages/api-types /workspace/packages/api-types
RUN npm run build
ENV NODE_ENV=production
EXPOSE 3000
CMD ["npm", "start"]
