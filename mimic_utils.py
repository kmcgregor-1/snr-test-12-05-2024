from frb_common import beam_model
import numpy as np
from datetime import datetime
import requests

from astropy import units as u
from astropy.coordinates import SkyCoord
import ephem

from ch_frb_l1.rpc_client import RpcClient
from chime_frb_api import frb_master

def angular_separation(ra_1, dec_1, ra_2, dec_2):
    """
    A function to calculate the angular separation of two coordinate ra/dec
    on the celestial sphere.

    NOTE: if both the first and second ra and dec values are numpy arrays
    representing numerous sources, the arrays should all be the same size.

    INPUT:
    ------

    ra_1 : float or np.array
        The ra coordinate(s) of the first source(s) in deg
    
    dec_1 : float or np.array
        The dec coordinate(s) of the first source(s) in deg

    ra_2 : float or np.array
        The ra coordinate(s) of the second source(s) in deg
    
    dec_2 : float or np.array
        The dec coordinate(s) of the second source(s) in deg
    """
    ra_1_r = ra_1 * np.pi / 180
    ra_2_r = ra_2 * np.pi / 180
    dec_1_r = dec_1 * np.pi / 180
    dec_2_r = dec_2 * np.pi / 180
    num_1 = (np.cos(dec_2_r) * np.sin(ra_2_r - ra_1_r)) ** 2
    num_2 = (
        np.cos(dec_1_r) * np.sin(dec_2_r)
        - np.sin(dec_1_r) * np.cos(dec_2_r) * np.cos(ra_2_r - ra_1_r)
    ) ** 2
    num = np.sqrt(num_1 + num_2)
    den = np.sin(dec_1_r) * np.sin(dec_2_r) + np.cos(dec_1_r) * np.cos(
        dec_2_r
    ) * np.cos(ra_2_r - ra_1_r)
    th = (180 / np.pi) * (np.arctan(num / den))
    return th


# TODO: figure out the best way to prescribe potential side-lobe stuff. Don't
# want this to get too complicated for now, though.
def get_sensitive_beam(ra, dec, t_stamp):
    """
    A function to calculate which beams are sensitive to a given SNR threshold
    """
    # Assure using the proper speed of light and clamping
    config = beam_model.current_config
    config["speed_of_light_mode"] = "current"
    config["use_1k_freqs_for_clamping"] = False

    # Get the current beam model configuration
    current_bm = beam_model.current_model_class(config)

    # Create a list of all beams to feed the beam model
    beams = np.arange(0, 256)
    beams = np.hstack((beams, beams + 1000, beams + 2000, beams + 3000))

    # Get the position of the beams
    bm_positions = current_bm.get_beam_positions(
        beams, freqs=[current_bm.clamp_freq]
    ).squeeze()
    print(bm_positions)
    # Turn the beam model position x, y pairs to ra, dec pairs
    ra_dec = []
    t_dt = datetime.fromtimestamp(t_stamp)
    for bm_pos in bm_positions:
        ra_dec.append(
            current_bm.get_equatorial_from_position(bm_pos[0], bm_pos[1], t_dt)
        )
    ra_dec = np.array(ra_dec)
    ra_beams = ra_dec[:, 0]
    dec_beams = ra_dec[:, 1]

    # Find the closest beam to the ra, dec of the source
    separation = angular_separation(ra_beams, dec_beams, ra, dec)
    closest_beam = int(beams[np.argmin(separation)])

    drao = current_bm.config["location"]
    coord = SkyCoord(ra, dec, frame="icrs", unit=(u.deg, u.deg))
    body = ephem.FixedBody()
    body._ra = coord.ra.radian
    body._dec = coord.dec.radian
    transit = drao.next_transit(body, t_dt).datetime()
    pos = np.array(
        current_bm.get_position_from_equatorial(coord.ra.deg, coord.dec.deg, transit)
    ).reshape(1, 2)
    fs = np.linspace(400.1953125, 800.1953125, 16384, endpoint=False)
    sensitivities = current_bm.get_sensitivity(closest_beam, pos, fs).squeeze()
    avg_sensitivity = np.mean(sensitivities)

    return closest_beam, avg_sensitivity

def get_bonsai_variances(beam_no, master):
    '''
    A function to retrieve the bonsai variances from the L1 node via rpc_client
    for the given beam number.
    '''
    print("Retrieving rpc_server address for beam {}...".format(beam_no))
    rpc_server = master.parameters.get_beam_info(beam_no)["rpc_server"]
    # Use the "heavy" rpc port for retrieving variances
    if rpc_server.endswith("5555"):
        rpc_server = rpc_server.replace("5555", "5556")
    print("rpc_server: {}".format(rpc_server))
    
    servers = {"get-variances-test": rpc_server}
    client = RpcClient(servers=servers)
    resp = client.get_bonsai_variances()
    print("Get variances response: {}".format(resp))
    print("resp json: {}".format(resp.json()))
    return resp.json()

