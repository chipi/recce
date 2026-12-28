# OpenMVS for a render node's dense mesh (`mesh/openmvs`), built the way its own CI builds it
# (vcpkg at the commit CI pins), headless, CPU. OpenMVS is AGPL-3.0: Recce runs its programs as
# separate processes from this image and links none of its code (docs/LICENSING.md).
#
# Build with scripts/build-openmvs-image.sh, which tags it `recce/openmvs:develop`, the name a node
# looks for. About 35 minutes on 24 cores the first time.
FROM ubuntu:24.04
ARG VCPKG_COMMIT=9eec002df1cd109f8f104cd966a763daf9751489
# The source the image a node ran from 2026-12-24 was built from, to two files that no program
# Recce runs is made from (a viewer shader, a docker script).
ARG OPENMVS_COMMIT=663dfe49549cbca15194f91345b942c0d20ed61c
ARG JOBS=24
ENV DEBIAN_FRONTEND=noninteractive VCPKG_ROOT=/opt/vcpkg VCPKG_FORCE_SYSTEM_BINARIES=1 VCPKG_MAX_CONCURRENCY=${JOBS}
RUN apt-get update -y && apt-get install -y build-essential git curl zip unzip tar cmake ninja-build pkg-config \
    autoconf-archive autoconf automake bison libtool libltdl-dev nasm python3 python3-dev \
    libxmu-dev libdbus-1-dev libxtst-dev libxi-dev libxinerama-dev libxcursor-dev xorg-dev libgl-dev libglu1-mesa-dev \
    libavcodec-dev libavformat-dev libavutil-dev libswscale-dev libswresample-dev gfortran
# Ubuntu 24.04's CMake 3.28 fails vcpkg's Ceres port (SuiteSparse::CHOLMOD try-compile); CI has a newer one.
RUN apt-get install -y python3-pip && python3 -m pip install --break-system-packages "cmake>=3.31" && cmake --version
RUN git clone https://github.com/microsoft/vcpkg.git $VCPKG_ROOT && cd $VCPKG_ROOT && git checkout $VCPKG_COMMIT && ./bootstrap-vcpkg.sh -disableMetrics
RUN git clone https://github.com/cdcseacave/openMVS.git /openMVS && git -C /openMVS checkout $OPENMVS_COMMIT
RUN cmake -S /openMVS -B /build -G Ninja -DCMAKE_BUILD_TYPE=Release -DVCPKG_ROOT=$VCPKG_ROOT -DOpenMVS_USE_CUDA=OFF \
    && cmake --build /build --parallel ${JOBS} && cmake --install /build --prefix /usr/local/openmvs \
    || (for f in /opt/vcpkg/buildtrees/*/config-*-out.log /opt/vcpkg/buildtrees/*/config-*-rel-CMakeConfigureLog.yaml.log; do echo "=== $f"; tail -60 "$f"; done; exit 1)
ENV PATH=/usr/local/openmvs/bin:/usr/local/openmvs/bin/OpenMVS:$PATH
LABEL org.recce.tool="openmvs" org.recce.openmvs.commit="${OPENMVS_COMMIT}"
