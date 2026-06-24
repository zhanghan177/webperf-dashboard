# ---- build stage ----
FROM golang:1.22 AS build

WORKDIR /src

# Cache module downloads.
COPY go.mod go.sum ./
RUN go mod download

# Build a small, static, cgo-free binary.
COPY . .
RUN CGO_ENABLED=0 GOOS=linux go build \
    -trimpath -ldflags="-s -w" \
    -o /out/worker .

# ---- final stage ----
FROM gcr.io/distroless/static-debian12:nonroot

WORKDIR /
COPY --from=build /out/worker /worker

# Default HTTP port (overridable via PORT env).
EXPOSE 9100

USER nonroot:nonroot
ENTRYPOINT ["/worker"]
