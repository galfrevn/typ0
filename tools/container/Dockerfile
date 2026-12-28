FROM alpine:3.22
ARG TARGETARCH
RUN apk add --no-cache ca-certificates libcurl git bash \
    && adduser -D -u 1000 agent && install -d -o agent /project
COPY --chmod=0755 agent-$TARGETARCH /usr/local/bin/agent
RUN agent --version
USER agent
ENV HOME=/home/agent
WORKDIR /project
ENTRYPOINT ["/usr/local/bin/agent"]
