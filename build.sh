#!/usr/bin/env bash

set -ex \
        && MIMIC_VERSION=$(date --iso-8601='hours') \
	&& docker build --tag chimefrb/mimic:$MIMIC_VERSION . \
	&& docker tag chimefrb/mimic:$MIMIC_VERSION chimefrb/mimic:latest

        #&& MIMIC_VERSION=$(dunamai from git --pattern '(?P<base>\d+\.\d+)(-?((?P<stage>[a-zA-Z]+)\.?(?P<revision>\d+)?))?$' --format {base}.{distance}) \
        # this line doesn't work because git tag --merged doesn't work on the git version 1.18.x installed on frb-analysis.
