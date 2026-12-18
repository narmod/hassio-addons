ARG BUILD_FROM
FROM $BUILD_FROM

# Python standard library only: no third-party dependency to audit or update.
RUN apk add --no-cache tzdata

COPY app /app

CMD [ "python3", "-u", "/app/agenda.py" ]
