FROM node:20-bookworm-slim

WORKDIR /app

RUN corepack enable

COPY package.json ./package.json
RUN yarn install --non-interactive

COPY . .

EXPOSE 3000

CMD ["yarn", "start"]
