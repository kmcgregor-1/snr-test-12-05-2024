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
    "frb_master_host": environ.get("FRB_MASTER_HOST", default="0.0.0.0"),
    "frb_master_port": environ.get("FRB_MASTER_PORT", default="8001"),
    "distributor_host": environ.get("DISTRIBUTOR_HOST", default="0.0.0.0"),
    "distributor_port": environ.get("DISTRIBUTOR_PORT", default="8002"),
}


# Listener to ensure everything is properly set up for mimic to work before
# the server process begins
@app.listener("before_server_start")
async def setup(app, loop):
    # Use the distributor functionality of the CHIME/FRB API to access the
    # distributor
    log.debug(
        "distributor_url: {}".format(
            "http://{}:{}".format(
                MIMIC_CONFIG["distributor_host"], MIMIC_CONFIG["distributor_port"]
            )
        )
    )
    dist = distributor.Distributor(
        base_url="http://{}:{}".format(
            MIMIC_CONFIG["distributor_host"], MIMIC_CONFIG["distributor_port"]
        )
    )
    # Check if there is currently a mimic distributor running. If not, make one
    distributors = dist.get_status()
    if not "mimic" in distributors:
        payload = {"distributor": "mimic"}
        dist.create_distributor(distributor_name="mimic", cleanup=True)


@app.listener("after_server_start")
async def notify_server_started(app, loop):
    log.info("Mimic server successfully started")


# Route for generating a pulse
@app.route("/generate-pulse", methods=["POST"], strict_slashes=True)
@doc.summary("Generate an array of intensities using simpulse")
@doc.consumes(models.FRBInjections, location="body")
async def generate_pulse(request):
    # Unpack requested arguments
    pulse_pars = request.json
    # Setup the commands and arguments necessary for spawning the simpulse
    # container
    image_name = "chimefrb/simpulse:latest"
    command = "python"
    arguments = ["-u", "/simpulse/generate_pulse.py", "run"]
    click_options = pulse_pars.keys()
    click_args = pulse_pars.values()
    distributor_url = "http://{}:{}/distributor/work/mimic".format(
        MIMIC_CONFIG["distributor_host"], MIMIC_CONFIG["distributor_port"]
    )
    click_options.append("--distributor_url")
    click_args.append(distributor_url)
    # Generate a uuid for the simpulse session
    # TODO: figure out how to best incorporate ids into workflow
    unique_id = str(uuid.uuid1()).split("-")[0]
    click_options.append("--unique_id")
    click_args.append(unique_id)
    log.debug("click_options: {}".format(click_options))
    log.debug("click_args: {}".format(click_args))
    for opt, arg in zip(click_options, click_args):
        arguments.append("--{}".format(opt)),
        arguments.append(arg)
    # Spawn simpulse job to generate an array on the cluster
    log.debug(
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
        job_name="simpulse-{}".format(unique_id),
    )
    return json(pulse_pars)


@app.get("/config", strict_slashes=True)
async def get_config(request):
    return json(MIMIC_CONFIG)

@app.post("/test-large-data", strict_slashes=True, stream=True)
@doc.consumes(models.Filename, location="body")
async def test_large_data(request):
    async def streaming(response):
        while True:
            body = await request.stream.read()
            if body is None:
                break
            body = body.decode("utf-8").replace("1", "A")
            await response.write(body)

    return stream(streaming)

    # log.info("{}".format(request))
    # #log.info("{}".format(request.json))
    # #log.info("serving file: {}".format(request.json["filename"]))
    # try:
    #     return await file_stream(request)
    # except Exception as e:
    #     raise ServerError(e)


@app.post("/test-json-encodability", strict_slashes=True)
@doc.consumes(models.Pulse, location="body")
async def test_json_encodability(request):
    # log.info("{}".format(request.json))
    return json(request.json)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8003, debug=True)
