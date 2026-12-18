ARG BUILD_FROM
FROM $BUILD_FROM

# nginx only: the gateway forwards Home Assistant's ingress to the Counterpoint server.
RUN apk add --no-cache nginx jq

COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD [ "/run.sh" ]
