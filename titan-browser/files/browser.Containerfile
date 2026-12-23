# The agent's browser: Microsoft's Playwright image (Chromium baked in) + the matching Playwright for Python,
# uBlock Origin Lite (checksum-pinned), and titan's br_server/br_proxy. Runs as the image's unprivileged pwuser.
FROM mcr.microsoft.com/playwright/python:v1.65.3-noble
RUN pip install --no-cache-dir playwright==1.65.3
ARG UBOL=2026.1127.1828
ARG UBOL_SHA256=bb9a7ef1babbd981259ef59bd12015462edc32161e6caf05b3c35b42a33108ff
RUN curl -fsSL -o /tmp/ubol.zip \
      "https://github.com/uBlockOrigin/uBOL-home/releases/download/${UBOL}/uBOLite_${UBOL}.chromium.zip" \
 && echo "${UBOL_SHA256}  /tmp/ubol.zip" | sha256sum -c - \
 && mkdir -p /opt/br/ubol \
 && python3 -c "import zipfile; zipfile.ZipFile('/tmp/ubol.zip').extractall('/opt/br/ubol')" \
 && rm /tmp/ubol.zip && chmod -R a+rX /opt/br
COPY br_server.py br_proxy.py /opt/br/
USER pwuser
WORKDIR /opt/br
ENV PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["python3", "/opt/br/br_server.py"]
CMD ["serve"]
