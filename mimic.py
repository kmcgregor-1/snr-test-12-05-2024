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
from chime_frb_api import distributor, frb_master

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
    "frb_master_host": environ.get("FRB_MASTER_HOST", default="localhost"),
    "frb_master_port": environ.get("FRB_MASTER_PORT", default="8001"),
    "redis_host": environ.get("REDIS_HOST", default="0.0.0.0"),
    "redis_port": environ.get("REDIS_PORT", default="6379"),
}


# Listener to ensure everything is properly set up for mimic to work before
# the server process begins
@app.listener("before_server_start")
async def setup(app, loop):
    # TODO: setup redis db connection?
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
    # Unpack requested arguments
    pulse_pars = request.json
    log.info("pulse_pars: {}".format(pulse_pars))
    # Setup the commands and arguments necessary for spawning the simpulse
    # container
    image_name = "chimefrb/simpulse:latest"
    command = "python"
    arguments = ["-u", "/simpulse/generate_pulse.py", "run"]
    click_options = list(pulse_pars.keys())
    click_args = list(pulse_pars.values())
    log.info("click_options: {}".format(click_options))
    log.info("click_args: {}".format(click_args))
    for opt, arg in zip(click_options, click_args):
        arguments.append("--{}".format(opt)),
        arguments.append("{}".format(arg))
    # Add frb master and redis url arguments
    arguments.append("--frb_master_url")
    arguments.append(
        "http://{}:{}/v1/code/beam-model/get-sensitivity".format(
            MIMIC_CONFIG["frb_master_host"], MIMIC_CONFIG["frb_master_port"]
        )
    )
    arguments.append("--redis_host")
    arguments.append("{}".format(MIMIC_CONFIG["redis_host"]))
    arguments.append("--redis_port")
    arguments.append("{}".format(MIMIC_CONFIG["redis_port"]))
    log.info(arguments)
    # Spawn simpulse job to generate an array on the cluster
    log.info(
        "frb_master_url: {}".format(
            "http://{}:{}".format(
                MIMIC_CONFIG["frb_master_host"], MIMIC_CONFIG["frb_master_port"]
            )
        )
    )
    frbm = frb_master.FRBMaster(
        base_url="http://{}:{}".format(
            MIMIC_CONFIG["frb_master_host"], MIMIC_CONFIG["frb_master_port"]
        )
    )
    await frbm.swarm.spawn_job(
        image_name=image_name,
        command=command,
        arguments=arguments,
        job_name="simpulse-{}".format(pulse_pars["unique_id"]),
    )
    return json(pulse_pars)


@app.get("/get-config", strict_slashes=True)
async def get_config(request):
    return json(MIMIC_CONFIG)


if __name__ == "__main__":
    mimic_host = "{}".format(MIMIC_CONFIG["mimic_host"])
    mimic_port = int(MIMIC_CONFIG["mimic_port"])
    app.run(host=mimic_host, port=mimic_port, debug=True)
