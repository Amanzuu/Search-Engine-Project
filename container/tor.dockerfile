FROM alpine:3.20

RUN apk add --no-cache tor ca-certificates

RUN mkdir -p /var/lib/tor && chown -R tor:tor /var/lib/tor /etc/tor

COPY --chown=tor:tor torrc /etc/tor/torrc

USER tor

EXPOSE 9050

CMD ["tor", "-f", "/etc/tor/torrc"]
