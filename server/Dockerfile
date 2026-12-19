# WeChat CloudRun (微信云托管) container for the Rust authoritative gateway.
# The service must listen on the port configured in container.config.json
# (containerPort) and bind 0.0.0.0 so the platform gateway can route to it.
FROM rust:1.100-bookworm AS builder
WORKDIR /src
COPY Cargo.toml Cargo.lock ./
COPY src src
RUN cargo build --release --locked --bin echo-front-server

FROM debian:bookworm-slim
RUN useradd --create-home --uid 10001 game
USER game
COPY --from=builder /src/target/release/echo-front-server /usr/local/bin/echo-front-server
ENV ECHO_HOST=0.0.0.0
ENV ECHO_PORT=3000
EXPOSE 3000
ENTRYPOINT ["/usr/local/bin/echo-front-server"]
