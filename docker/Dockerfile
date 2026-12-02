# The hosted runner: `ssbu-arena serve` plus everything the game needs, in a container with its OWN /dev/shm,
# process namespace and X display, so it cannot see or kill a game running on the host.
#
# The image contains NO game files: the ssbu-recomp checkout (built from your own dump) is mounted at run time.
# Ubuntu 24.04 on purpose: the game binary links FFmpeg 6 (libavformat.so.60). SDL3 is not packaged for 24.04, so the
# host's own build is mounted too (see docker-compose.yml).
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-venv python3-pip git ca-certificates binutils procps \
        xvfb x11-utils xdotool ffmpeg \
        libfreetype6 libssl3 libavformat60 libavcodec60 libswscale7 libswresample4 libavutil58 \
        libgl1 libvulkan1 mesa-vulkan-drivers libopus0 libpulse0 libxkbcommon0 \
    && rm -rf /var/lib/apt/lists/*
# a fixed non-root user (override the id with --user to match the owner of the token file)
RUN userdel -r ubuntu 2>/dev/null; useradd -m -u 1000 runner
COPY --chown=runner pyproject.toml README.md /opt/ssbu-gym/
COPY --chown=runner src /opt/ssbu-gym/src
COPY --chown=runner example_submissions /opt/ssbu-gym/example_submissions
COPY --chown=runner runtime /opt/ssbu-gym/runtime
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -e /opt/ssbu-gym
COPY docker/entrypoint.sh docker/init-volumes.sh /usr/local/bin/
RUN chmod 755 /usr/local/bin/entrypoint.sh /usr/local/bin/init-volumes.sh && mkdir /spool && chown runner /spool
# HOME is fixed so that any --user id works (an id without a passwd entry would get HOME=/)
ENV SSBU_LOG_DIR=/home/runner/.cache/ssbu_gym HOME=/home/runner PATH=/opt/venv/bin:$PATH LD_LIBRARY_PATH=/usr/local/lib \
    SSBU_RECOMP_DIR=/recomp SSBU_RUNNER_SPOOL=/spool SSBU_RUNNER_LOCK=/tmp/ssbu_game.lock \
    SSBU_RUNNER_HOST=0.0.0.0 SSBU_RUNNER_PORT=8080 DISPLAY=:99
USER runner
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["ssbu-arena", "serve"]
