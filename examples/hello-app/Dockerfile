FROM python:3.13.18-slim-bookworm

WORKDIR /app

# Keep the non-root runtime readable even when the checkout used umask 077.
COPY --chmod=0444 app.py /app/app.py

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER 65532:65532

EXPOSE 8080

HEALTHCHECK --interval=10s --timeout=10s --start-period=5s --retries=3 \
    CMD ["python", "/app/app.py", "--healthcheck"]

CMD ["python", "/app/app.py"]
