# Production image for the public Karma Group / Mr. Nuts website (karma-grp.com).
#
# Stage 1 runs the static site generator (Python standard library only, no
# dependencies) and checks the output. Stage 2 is Caddy, which serves the files
# and gets the TLS certificate itself, so the image is the whole service.
FROM python:3.12-slim AS build
WORKDIR /website
COPY src ./src
COPY static ./static
# A failed check fails the image build, so a broken link never ships.
RUN python3 src/build.py && python3 src/check.py

FROM caddy:2-alpine
COPY Caddyfile /etc/caddy/Caddyfile
COPY --from=build /website/site /srv
EXPOSE 80 443
