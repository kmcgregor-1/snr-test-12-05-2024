#!/usr/bin/env python
# -*- coding: utf-8 -*-

# Logging
import logging

# For making interfacing with frb-master
import requests

# Environment variables
from os import environ

# API imports
from sanic import Sanic
from sanic_openapi import swagger_blueprint, doc
from sanic.response import json, file_stream, stream
from sanic.exceptions import ServerError

# Asynchronous processing
import asyncio

# Unique ids to track jobs/injections
import uuid

# Import data models
from models import models

# CHIME/FRB API
from chime_frb_api import frb_master

# Utilities for mimic API
from mimic_utils import get_bonsai_variances

# Logging Config
LOGGING_CONFIG = {}
logging_format = "[%(asctime)s] %(process)d-%(levelname)s "
logging_format += "%(module)s::%(funcName)s():l%(lineno)d: "
logging_format += "%(message)s"

# Configure Logging
logging.basicConfig(format=logging_format, level=logging.DEBUG)
log = logging.getLogger()

# Create the mimic app
app = Sanic("mimic", log_config=LOGGING_CONFIG)

# OpenAPI blueprints
app.blueprint(swagger_blueprint)

# API configuration from environment variables
MIMIC_CONFIG = {
    "mimic_host": environ.get("MIMIC_HOST", default="0.0.0.0"),
    "mimic_port": environ.get("MIMIC_PORT", default="8003"),
    "simpulse_host": environ.get("SIMPULSE_HOST", default="0.0.0.0"),
    "simpulse_port": environ.get("SIMPULSE_PORT", default="8004"),
    "frb_master_host": environ.get("FRB_MASTER_HOST", default="0.0.0.0"),
    "frb_master_port": environ.get("FRB_MASTER_PORT", default="8001"),
}

master = frb_master.FRBMaster("http://{}:{}".format(MIMIC_CONFIG["frb_master_host"], MIMIC_CONFIG["frb_master_port"]))

# Listener to ensure everything is properly set up for mimic to work before
# the server process begins
@app.listener("before_server_start")
async def setup(app, loop):
    pass


@app.listener("after_server_start")
async def notify_server_started(app, loop):
    log.info("Mimic server successfully started")


# Route for generating a pulse
@app.route("/generate-pulse", methods=["POST"], strict_slashes=True)
@doc.summary("Generate an array of intensities using simpulse")
@doc.consumes(models.FRBInjections, location="body")
async def generate_pulse(request):
    log.info("Beginning generate-pulse routine...")
    # Unpack requested arguments (a model for the pulse parameters
    # to be sent can be found in `models/models.py`)
    pulse_pars = request.json
    log.info("pulse_pars: {}".format(pulse_pars))
    # Make a request to the set of simpulse containers running on the cluster
    # as a part of the injections stack to inject a pulse
    simpulse_url = "http://{}:{}/inject-pulse".format(
        MIMIC_CONFIG["simpulse_host"], MIMIC_CONFIG["simpulse_port"]
    )
    requests.post(simpulse_url, json=pulse_pars)
    return json(pulse_pars)


@app.route("/test-get-variances", methods=["POST"], strict_slashes=True)
@doc.consumes(models.FRBInjections, location="body")
async def get_variances(request):
    log.info("Testing getting variances...")
    test = get_bonsai_variances(8, master)
    log.info("test from get_variances: {}".format(test))
    return json(test)


# Check the configuration of the application
@app.get("/get-config", strict_slashes=True)
async def get_config(request):
    return json(MIMIC_CONFIG)


# Run the application on the specified host:port URL
if __name__ == "__main__":
    mimic_host = "{}".format(MIMIC_CONFIG["mimic_host"])
    mimic_port = int(MIMIC_CONFIG["mimic_port"])
    app.run(host=mimic_host, port=mimic_port, debug=True)
