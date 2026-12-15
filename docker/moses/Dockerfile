FROM ubuntu:22.04 AS build

ARG COGUTIL_COMMIT=ad20fb4a80bb5bfdf6421938fdba3b9fd1523bb3
ARG MOSES_COMMIT=f88ccd3279f3dd853e8c23103be5376a0e7eafc1
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    build-essential \
    cmake \
    git \
    libboost-all-dev \
    && rm -rf /var/lib/apt/lists/*

RUN git clone --filter=blob:none https://github.com/opencog/cogutil.git /tmp/cogutil \
    && git -C /tmp/cogutil checkout "${COGUTIL_COMMIT}" \
    && cmake -S /tmp/cogutil -B /tmp/cogutil-build \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX=/opt/opencog \
        -DCMAKE_INSTALL_LIBDIR=lib \
    && cmake --build /tmp/cogutil-build -j2 \
    && cmake --install /tmp/cogutil-build

RUN git clone --filter=blob:none https://github.com/opencog/moses.git /tmp/moses \
    && git -C /tmp/moses checkout "${MOSES_COMMIT}"

RUN cmake -S /tmp/moses -B /tmp/moses-build \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX=/opt/opencog \
    -DCMAKE_PREFIX_PATH=/opt/opencog

RUN cmake --build /tmp/moses-build \
    --target moses-exec eval-table gen-table gen-disj-conj combo-fmt-converter -j2

RUN cmake --build /tmp/moses-build --target combo-man moses-man feature-man -j2

RUN cmake --build /tmp/moses-build \
    --target eval-diversity eval-candidate eval-candidate-likelihood fs-main eval-features -j2

RUN cmake --install /tmp/moses-build

FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    libboost-date-time1.74.0 \
    libboost-filesystem1.74.0 \
    libboost-program-options1.74.0 \
    libboost-regex1.74.0 \
    libboost-serialization1.74.0 \
    libboost-system1.74.0 \
    libboost-thread1.74.0 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /opt/opencog /opt/opencog
COPY --from=build /tmp/moses/LICENSE /licenses/MOSES-LICENSE
COPY --from=build /tmp/moses/LICENSE.Apache /licenses/MOSES-APACHE-2.0
COPY --from=build /tmp/cogutil/LICENSE /licenses/COGUTIL-LICENSE
COPY --from=build /tmp/cogutil/LICENSE.Apache /licenses/COGUTIL-APACHE-2.0
ENV LD_LIBRARY_PATH=/opt/opencog/lib
ENTRYPOINT ["/opt/opencog/bin/moses"]
