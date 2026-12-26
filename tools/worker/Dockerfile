FROM buildpack-deps:bookworm-scm
COPY --chmod=0755 agent /usr/local/bin/agent
COPY revision /revision
RUN useradd -m -u 1000 runner && install -d -o runner /project
USER runner
WORKDIR /home/runner
RUN set -eu; name="$(agent --version)"; dir=".${name%% *}"; mkdir "$dir"; \
    printf '%s\n' '{"sandbox":"offline","providers":{"remote":{"base_url":"http://10.33.0.7/v1"}}}' > "$dir/config.json"
ADD --chown=runner project.tar /project/
WORKDIR /project
CMD ["sleep", "360"]
