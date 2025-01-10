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
    && apt-get install -y build-essential git gcc cmake autoconf \
    libtool pkg-config fftw-dev libfftw3-dev libpython3-dev python3-dev libhdf5-dev \
    && pip install --no-cache-dir -r requirements.txt \
    && rm -rf \
        /var/cache/debconf/*-old \
        /var/lib/apt/lists/* \
        /tmp/* \
        /var/tmp/* \
        /usr/share/man \
        /usr/share/doc \
        /usr/share/doc-base

# install cfbm files
RUN python /usr/local/lib/python3.6/site-packages/cfbm/bm_data/get_data.py

# move python header file to correct directory
RUN mkdir /usr/include/python3.6
RUN mv /mimic/Python.h /usr/include/python3.6/Python.h

# get simpulse directory from GitHub
RUN git clone --branch py3 https://github.com/kmsmith137/simpulse.git
WORKDIR /mimic/simpulse
RUN make all install
WORKDIR /mimic
