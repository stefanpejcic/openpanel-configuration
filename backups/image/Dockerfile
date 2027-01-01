# openpanel/backups: restic for Backups v2, rclone only for WebDAV and Dropbox. The versions and checksums go up together
FROM docker.io/library/alpine:3.22 AS get
ARG TARGETARCH=amd64
ARG RESTIC=0.20.0
ARG RCLONE=1.76.1
RUN set -eu; \
    case "$TARGETARCH" in \
      amd64) r=0ccd9fa7885074a24603b051e01bf9bd8b5e45d6a1791e9d9887e9e9372107f7; c=76e009a1d5d9325eeec3f9e0f6140c48f7b06a8cc66cec4d8ce8f1024ffa6c31 ;; \
      arm64) r=1188daded239bccb5952a01d2ad33e77a0d3dc34f9d9fc1e7fdda618d44938ef; c=3eef4b7ed3f71f9d8c37ab63939caafb35f61441819bb91c53b4ce5c1181c698 ;; \
      *) echo "no build for $TARGETARCH"; exit 1 ;; \
    esac; \
    wget -qO /restic.bz2 "https://github.com/restic/restic/releases/download/v$RESTIC/restic_${RESTIC}_linux_$TARGETARCH.bz2"; \
    wget -qO /rclone.zip "https://github.com/rclone/rclone/releases/download/v$RCLONE/rclone-v$RCLONE-linux-$TARGETARCH.zip"; \
    printf '%s  /restic.bz2\n%s  /rclone.zip\n' "$r" "$c" | sha256sum -c -; \
    bunzip2 /restic.bz2; unzip -qj /rclone.zip '*/rclone' -d /; chmod 755 /restic /rclone

FROM docker.io/library/alpine:3.22
# ssh is for SFTP, restic runs it itself. op-askpass hands over the password when opencli puts a key on the server
RUN apk add --no-cache ca-certificates openssh-client-default openssh-keygen \
    && command -v ssh sftp ssh-keygen \
    && printf '#!/bin/sh\nprintf "%%s\\n" "$OP_PASS"\n' > /usr/local/bin/op-askpass && chmod 755 /usr/local/bin/op-askpass
COPY --from=get /restic /rclone /usr/local/bin/
