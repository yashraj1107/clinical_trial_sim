FROM docker.io/library/node:18-alpine AS builder

WORKDIR /app

COPY package.json .
RUN npm install

COPY public/ public/
COPY src/ src/

RUN npm run build

# Production stage — nginx to serve static files
FROM docker.io/library/nginx:alpine

COPY --from=builder /app/build /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 3000

CMD ["nginx", "-g", "daemon off;"]
