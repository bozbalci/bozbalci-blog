FROM docker.io/node:22-bookworm-slim

WORKDIR /app

COPY ./package.json ./pnpm-lock.yaml /app/

RUN corepack enable && pnpm install --frozen-lockfile

ENV PATH=./node_modules/.bin/:$PATH
