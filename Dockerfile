# build image
FROM python:3.9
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
    && apt-get install -y build-essential git gcc cmake autoconf \
    libtool pkg-config fftw-dev libfftw3-dev libpython3.9-dev python3-dev\
    && pip install --no-cache-dir -r requirements2.txt \
    && rm -rf \
        /var/cache/debconf/*-old \
        /var/lib/apt/lists/* \
        /tmp/* \
        /var/tmp/* \
        /usr/share/man \
        /usr/share/doc \
        /usr/share/doc-base

# get simpulse directory from GitHub
RUN git clone --branch py3 https://github.com/kmsmith137/simpulse.git
WORKDIR /mimic/simpulse
RUN make all install
WORKDIR /mimic
