FROM alpine:edge@sha256:2dea97a48e36f00d50cb2bb9dda99384da355affd1e2041e85dcf20321d9cc83
RUN apk add --no-cache llama-server=1.0.0-r0 libggml-cpu=1.0.0-r0
USER 10001:10001
ENTRYPOINT ["llama-server"]
