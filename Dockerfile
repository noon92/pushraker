# pushraker standalone: notifications for one or more Klipper printers,
# from any machine on the network that can reach their Moonraker.
#
#   docker run -d --name pushraker --network host -v pushraker-data:/data \
#       --restart unless-stopped ghcr.io/noon92/pushraker
#
# To build it from this folder instead: docker build -t pushraker . and
# pushraker in place of ghcr.io/noon92/pushraker.
#
# Then open http://<this machine>:4665/ and add the printers.
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE LICENSES-THIRD-PARTY.txt ./
COPY src ./src
# (the Moonraker connector comes in the package: pyproject.toml)
COPY harnesses/moonraker ./harnesses/moonraker
RUN pip install --no-cache-dir ".[standalone]"
# Pushraker runs as this user, not as root, wherever the data folder is
# this user's: a new volume takes /data as it is here. An install from
# before, whose folder is root's, keeps running as root
# (src/pushraker/standalone/owner.py says how it is decided at each start)
RUN useradd --system --uid 4665 --create-home pushraker \
    && mkdir /data && chown pushraker:pushraker /data
ENV PUSHRAKER_DATA=/data
# The port is the docker run -p's to set, not the page's
ENV PUSHRAKER_DOCKER=1
VOLUME /data
EXPOSE 4665
CMD ["python", "-m", "pushraker", "standalone"]
