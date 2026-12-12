# Baby Buddy (github.com/babybuddy/babybuddy, BSD-2-Clause) as packaged by LinuxServer.io (arm64 and amd64), plus a
# small "pineapple" module: Italian by default, sign-in through Pineapple Hub and the 📖 Guida per neogenitori.
ARG BABYBUDDY_IMAGE=lscr.io/linuxserver/babybuddy:latest
FROM ${BABYBUDDY_IMAGE}
COPY pineapple /app/www/public/pineapple
RUN grep -rl 'babybuddy.settings.base' /etc/s6-overlay/s6-rc.d/ | xargs sed -i 's/babybuddy\.settings\.base/pineapple.settings/g' \
    && grep -rq 'pineapple.settings' /etc/s6-overlay/s6-rc.d/svc-babybuddy/run \
    && python3 /app/www/public/pineapple/patch_nav.py
