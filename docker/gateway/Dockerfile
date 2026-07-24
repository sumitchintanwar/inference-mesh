# Build stage
FROM golang:1.22-alpine AS builder

# Install protoc and protobuf-dev for compiling gRPC definitions
RUN apk add --no-cache protoc protobuf-dev

# Install Go plugins for protoc
RUN go install google.golang.org/protobuf/cmd/protoc-gen-go@latest && \
    go install google.golang.org/grpc/cmd/protoc-gen-go-grpc@latest

WORKDIR /app

# Copy the entire gateway directory to ensure paths align for go modules
COPY gateway/ ./

# Generate protobufs before tidy so Go can find the generated imports
RUN mkdir -p proto/inferencepb
RUN protoc -Iproto --go_out=proto/inferencepb --go_opt=paths=source_relative \
           --go-grpc_out=proto/inferencepb --go-grpc_opt=paths=source_relative \
           proto/inference.proto

# Fetch dependencies and verify module is clean
RUN go mod tidy

# Build the statically linked Go binary
RUN CGO_ENABLED=0 GOOS=linux go build -ldflags="-w -s" -o gateway-server ./cmd/server.go

# Runtime stage - minimal alpine image
FROM alpine:3.19
WORKDIR /app

# Install ca-certificates for external HTTPS calls (e.g. to Supabase) and curl for healthchecks
RUN apk add --no-cache ca-certificates curl

# Copy the compiled binary from the builder stage
COPY --from=builder /app/gateway-server .

EXPOSE 8080

CMD ["./gateway-server"]
