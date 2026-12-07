FROM alpine:3.25

RUN apk add --no-cache openssh-server openssh-client musl-utils \
    && adduser -D -H -h /var/empty -s /sbin/nologin jump \
    && mkdir -p /run/sshd /etc/ssh-jump \
    && passwd -u jump

COPY entrypoint /usr/local/bin/entrypoint
COPY principals /usr/local/bin/principals
RUN chmod 0755 /usr/local/bin/entrypoint /usr/local/bin/principals

EXPOSE 2222
ENTRYPOINT ["/usr/local/bin/entrypoint"]
