#!/usr/bin/env bash

echo ${MIMIC_VERSION};
echo "Pushing latest mimic image to dockerhub"
docker push chimefrb/mimic;
