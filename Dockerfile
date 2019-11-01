# Image for multi-stage build to get L1 stuff
FROM chimefrb/ch-frb-l1-utils:latest

# build image
FROM chimefrb/frb-common:latest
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
    && apt-get install -y build-essential git gcc \
    && pip install --no-cache-dir -r requirements.txt \
    && rm -rf \
        /var/cache/debconf/*-old \
        /var/lib/apt/lists/* \
        /tmp/* \
        /var/tmp/* \
        /usr/share/man \
        /usr/share/doc \
        /usr/share/doc-base

# get ch-frb-l1-utils dependencies
#WORKDIR /mimic/ch_frb_l1
#COPY --from=0 /ch_frb_l1_utls/ch_frb_l1/ .
