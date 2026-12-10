FROM ghcr.io/home-assistant/base-python:3.13-alpine3.22

ARG BUILD_VERSION=dev
ARG BUILD_ARCH=unknown

LABEL \
  io.hass.version="${BUILD_VERSION}" \
  io.hass.type="app" \
  io.hass.arch="${BUILD_ARCH}"

RUN apk add --no-cache \
      asterisk \
      asterisk-sample-config \
      ca-certificates \
    && mkdir -p \
      /etc/asterisk \
      /var/lib/asterisk/agi-bin \
      /var/log/asterisk \
      /var/run/asterisk \
      /var/spool/asterisk

COPY rootfs /
COPY run.sh /run.sh

RUN chmod 0755 \
      /run.sh \
      /opt/phone_guard/render_config.py \
      /var/lib/asterisk/agi-bin/phone_guard.py

CMD ["/run.sh"]
