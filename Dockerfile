# build image
FROM chimefrb/frb-common:better-primary
LABEL maintainer="CHIME/FRB Collaboration"

# set the $(HOME) environment variable
ENV HOME /usr

# add folder contents
ADD . /mimic

# set working directory
WORKDIR /mimic

# install necessary dependencies for mimic
RUN set -ex \
    && apt-get update \
    && apt-get install -y build-essential gcc cmake autoconf \
    libtool pkg-config fftw-dev libfftw3-dev vim git \
    && /usr/local/bin/python -m pip install --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt \
    && rm -rf \
        /var/cache/debconf/*-old \
        /var/lib/apt/lists/* \
        /tmp/* \
        /var/tmp/* \
        /usr/share/man \
        /usr/share/doc \
        /usr/share/doc-base

# get simpulse directory from GitHub
# RUN git clone --branch py3 https://github.com/kmsmith137/simpulse.git
WORKDIR /mimic/simpulse
RUN make all install
WORKDIR /mimic