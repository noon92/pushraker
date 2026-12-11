# pushraker standalone: notifications for one or more Klipper printers,
# from any machine on the network that can reach their Moonraker.
#
#   docker build -t pushraker .
#   docker run -d --name pushraker -p 4665:4665 -v pushraker-data:/data \
#       --restart unless-stopped pushraker
#
# Then open http://<this machine>:4665/ and add the printers.
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir ".[standalone,webrtc]"
ENV PUSHRAKER_DATA=/data
VOLUME /data
EXPOSE 4665
CMD ["python", "-m", "pushraker", "standalone"]
