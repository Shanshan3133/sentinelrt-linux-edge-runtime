FROM ubuntu:24.04 AS build
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake ca-certificates git python3 python3-venv libgtest-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY . .
RUN cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DFETCHCONTENT_SOURCE_DIR_GOOGLETEST=/usr/src/googletest \
    && cmake --build build -j2 \
    && ctest --test-dir build --output-on-failure \
    && python3 -m unittest discover -s tests -v

FROM ubuntu:24.04
RUN apt-get update && apt-get install -y --no-install-recommends python3 openssl libstdc++6 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/sentinelrt
COPY --from=build /src/build/sentinel-runtime /usr/local/bin/
COPY --from=build /src/build/sentinel-net /usr/local/bin/
COPY sentinelrt ./sentinelrt
COPY config ./config
USER 65534:65534
CMD ["python3", "-m", "sentinelrt.cli", "supervise", "--", "sentinel-runtime"]
