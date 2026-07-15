FROM node:20-alpine
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm install --omit=dev
COPY index.js instrumentation.js otel-log.js ./
EXPOSE 8080
CMD ["node", "--require", "./instrumentation.js", "index.js"]
