import requests
import json
import threading
import copy
import numpy as np
import logging
import h5py
import cfbm

from time import time, sleep
from datetime import datetime as dt, timedelta as td
from pytz import UTC

from injectiondriver.definitions import (
    DEFAULT_INJ_DICT,
    INJ_DATE_FORMAT,
    FRB_DTYPE,
    delay_from_dm,
)

bm = cfbm.CompositeBeamModel(interpolate_bad_freq=False)

bad_beams = [3192,
 3193,
 3194,
 3195,
 3196,
 3197,
 3198,
 3199,
 3200,
 3201,
 3202,
 3203,
 3204,
 3205,
 3206,
 3207,
 3208,
 3209,
 3210,
 3211,
 3212,
 3213,
 3214,
 3215,
 3224,
 3225,
 3226,
 3227,
 3228,
 3229,
 3230,
 3231,
 3248,
 3249,
 3250,
 3251,
 3252,
 3253,
 3254,
 3255] 


class RequestThread(threading.Thread):
    def __init__(self, url, endpoint, injection_payload, current_idx, frbs):
        threading.Thread.__init__(self)
        self.url = url
        self.endpoint = endpoint
        self.payload = injection_payload
        self.current_idx = current_idx
        self.frbs = frbs

    def run(self):
        sgr_dm = 332
        dm_err = 4.*5.
        beam_x = self.payload["beam_x"]
        beam_y = self.payload["beam_y"]
        injection_time = dt.strptime(self.payload["injection_time"], INJ_DATE_FORMAT)
        inj_ra, inj_dec = np.squeeze(bm.get_equatorial_from_position(beam_x, beam_y, injection_time))

        is_sgr_dm = self.payload["dm"] > (sgr_dm - dm_err) and self.payload["dm"] < (sgr_dm + dm_err)

        sgr_dec_min = 21. 
        is_sgr_dec = inj_dec > sgr_dec_min

        is_sgr = is_sgr_dm and is_sgr_dec

        if is_sgr:
            print(
                "Injection is in SGR DM and position range! Not injecting."
            )
            uuid = None
            return uuid

        try:
            print("making request to mimic")
            r = requests.post(self.url + self.endpoint, json=self.payload, timeout=35)
            # set to 5 seconds longer than the timeout for mimic's internal calls.
            print("request status receieved: {}".format(r.status_code))
            if r.status_code == 200:
                print("Injected event {}".format(self.current_idx))
                self.frbs["injected"][self.current_idx] = True

                try:
                    uuid = r.json()
                    print(
                        "Successfully injected event {} with uuid {}".format(
                            self.current_idx, uuid
                        )
                    )
                    
                except Exception as e:
                    uuid = None
                    print(
                        "Could not JSONDecode (). Got following error: {}".format(e)
                    )
            else:
                print(
                    "Could not successfully inject. This is the HTTP response I got {} {}".format(
                        r.status_code, r.text
                    )
                )
                uuid = None
        except Exception as e:
                print(
                    "Could not inject at all! Got exception {}".format(e)
                )
                uuid = None



class InjectionHandler(object):
    """
    Works on injecting a list of FRBs into a given beam.
    Allows for getting status updates.
    """

    def __init__(
        self,
        beams,
        frbs,  # either numpy array or H5 dataset.
        injection_program_name,
        mimic_url,
        injection_endpoint,
        injection_wait_time,
        injection_future_time,
        dry_run=False,
        dm_spacing=True,
    ):

        if isinstance(frbs, h5py.Dataset):
            self.dataset = frbs
            self.frbs = self.dataset[()]
        else:
            self.dataset = None
            self.frbs = frbs

        self.injection_program_name = injection_program_name
        self.url = mimic_url
        self.endpoint = injection_endpoint
        self.injection_wait_time = injection_wait_time
        self.injection_future_time = injection_future_time
        self.dry_run = dry_run
        self.dm_spacing = dm_spacing

        self.logger = logging.getLogger(
            name="InjectionHandler"
        )
        self.current_idx = 0
         
        self.run = True
        self.perform_injections()

    def check_mimic_health(self):
        healthcheck_url = f"{self.url}/healthcheck"
        try:
            response = requests.get(healthcheck_url, timeout=5)
            if response.status_code == 200:
                return True
        except requests.RequestException as e:
            self.logger.error(f"Healthcheck failed: {e}")
        return False

    def kill_mimic(self):
        self.logger.warning("Killing mimic.py...")
        # Find and kill the mimic.py process
        try:
            for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
                if 'mimic.py' in proc.info['cmdline']:
                    os.kill(proc.info['pid'], signal.SIGTERM)
                    self.logger.info(f"Killed mimic.py with PID {proc.info['pid']}")
        except Exception as e:
            self.logger.error(f"Error killing mimic.py: {e}")

    def restart_mimic(self):
        self.logger.warning("Restarting mimic.py...")
        # Restart mimic.py
        subprocess.Popen([sys.executable, '/mimic/mimic.py'])
        self.resume_injections()

    def perform_injections(self, n_threads=8):
        """
        Performs a loop of injections
        """
        while self.run and (self.current_idx < len(self.frbs)):

            # Perform healthcheck
            if not self.check_mimic_health():
                self.logger.warning("Mimic healthcheck failed, pausing injections...")
                self.pause_injections()

                self.logger.warning("Mimic healthcheck failed, killing mimic.py...")
                self.kill_mimic()

                self.logger.warning("Mimic healthcheck failed, restarting mimic.py...")
                self.restart_mimic()

                self.logger.warning("Mimic healthcheck failed, resuming injections...")
                self.resume_injections()

            if self.frbs['to_inject'][self.current_idx]:
                payloads = []
                # Loop through four indices to be threaded at once
                for idx in [self.current_idx + i for i in range(0, n_threads)]:
                    # Make a payload
                    injection_payload = copy.copy(DEFAULT_INJ_DICT)
                    injection_payload["injection_program"] = self.injection_program_name
                    injection_payload["injection_program_id"] = int(self.frbs['injection_program_id'][idx])
                    injection_payload["beam_no"] = int(self.frbs['beam_no'][idx])
                    injection_payload["beam_x"] = float(self.frbs["beam_x"][idx])
                    injection_payload["beam_y"] = float(self.frbs["beam_y"][idx])
                    injection_payload["dm"] = float(self.frbs["dm"][idx])
                    injection_payload["tau_1_ghz_ms"] = float(self.frbs["tau_1_ghz"][idx])
                    injection_payload["pulse_width_ms"] = float(self.frbs["pulse_width_ms"][idx])
                    injection_payload["fluence_jy_ms"] = float(self.frbs["fluence"][idx])
                    injection_payload["spindex"] = float(self.frbs["spindex"][idx])
                    injection_payload["running"] = float(self.frbs["running"][idx])
                    current_time = UTC.localize(dt.utcnow())
                    injection_time = current_time + td(seconds=self.injection_future_time)
                    injection_payload["injection_time"] = injection_time.strftime(INJ_DATE_FORMAT)
                    payloads.append(injection_payload)

                threads = []
                for payload, idx in zip(payloads, [self.current_idx + i for i in range(0, n_threads)]):
                    thread = RequestThread(self.url, self.endpoint, payload, idx, self.frbs)
                    thread.start()
                    threads.append(thread)
                for thread in threads:
                    thread.join()
                self.current_idx += n_threads

        print("Finished injecting")
        self.run = False  # if it comes out of the loop after finishing the list


    def inject_frb(self, idx):
        """
        Makes the injection dictionary and injects the current frb
        """
        #current_frb = self.frbs[self.current_idx]
        injection_payload = copy.copy(DEFAULT_INJ_DICT)
        injection_payload["injection_program"] = self.injection_program_name
        injection_payload["beam_no"] = int(self.frbs['beam_no'][idx])
        #injection_payload["injection_program_id"] = int(current_frb['injection_program_id'])
        injection_payload["beam_x"] = float(self.frbs["beam_x"][idx])
        injection_payload["beam_y"] = float(self.frbs["beam_y"][idx])
        injection_payload["dm"] = float(self.frbs["dm"][idx])
        injection_payload["tau_1_ghz_ms"] = float(self.frbs["tau_1_ghz"][idx])
        injection_payload["pulse_width_ms"] = float(self.frbs["pulse_width_ms"][idx])
        injection_payload["fluence_jy_ms"] = float(self.frbs["fluence_jy_ms"][idx])
        injection_payload["spindex"] = float(self.frbs["spindex"][idx])
        injection_payload["running"] = float(self.frbs["running"][idx])
        current_time = UTC.localize(dt.utcnow())
        injection_time = current_time + td(seconds=self.injection_future_time)
        injection_payload["injection_time"] = injection_time.strftime(INJ_DATE_FORMAT)
    
        r117_dm = 219.4
        dm_err = 4.*5.
        is_r117_dm = injection_payload["dm"] > (r117_dm - dm_err) and injection_payload["dm"] < (r117_dm + dm_err)

        r117_ra = 347.37221644992553
        r117_dec = 48.79604598363602
        
        beam_x = injection_payload["beam_x"]
        beam_y = injection_payload["beam_y"]
        inj_ra, inj_dec = np.squeeze(bm.get_equatorial_from_position(beam_x, beam_y, injection_time))
        
        #is_r117_ra = inj_ra > r117_ra - 3 and inj_ra < r117_ra + 3
        #is_r117_dec = inj_dec > r117_dec - 3 and inj_dec < r117_dec + 3

        #is_r117_pos = is_r117_ra and is_r117_dec

        #is_r117 = is_r117_dm and is_r117_pos

        sgr_dm = 332

        is_sgr_dm = injection_payload["dm"] > (sgr_dm - dm_err) and injection_payload["dm"] < (sgr_dm + dm_err)

        sgr_dec_min = 21. 
        is_sgr_dec = inj_dec > sgr_dec_min

        is_sgr = is_sgr_dm and is_sgr_dec

        #if is_r117:
        #    print(
        #        "Injection is in R117 DM and position range! Not injecting."
        #    )
        #    uuid = None
        #    return uuid
        
        if is_sgr:
            print(
                "Injection is in SGR DM and position range! Not injecting."
            )
            uuid = None
            return uuid
        
        if injection_payload["beam_no"] in bad_beams:
            print(
                "Injection is in a bad beam! Not injecting."
            )
            uuid = None
            return uuid

        if not self.dry_run:
            print(
                "Injecting {} with {}".format(
                    self.url + self.endpoint, json.dumps(injection_payload)
                )
            )
            try:
                print("making request to mimic")
                r = requests.post(self.url + self.endpoint, json=injection_payload, timeout=35)
                # set to 5 seconds longer than the timeout for mimic's internal calls.
                print("request status receieved: {}".format(r.status_code))
                if r.status_code == 200:
                    print("Injected event {}".format(self.current_idx))
                    self.frbs["injected"][self.current_idx] = True

                    try:
                        uuid = r.json()
                        print(
                            "Successfully injected event {} with uuid {}".format(
                                self.current_idx, uuid
                            )
                        )
                        
                    except Exception as e:
                        uuid = None
                        print(
                            "Could not JSONDecode (). Got following error: {}".format(e)
                        )
                else:
                    print(
                        "Could not successfully inject. This is the HTTP response I got {} {}".format(
                            r.status_code, r.text
                        )
                    )
                    uuid = None
        
            except Exception as e:
                self.logger.warning(
                    "Could not inject at all! Got exception {}".format(e)
                )
                uuid = None

        else:
            print("DRY_RUN: Injected event {}".format(self.current_idx))
            uuid = "dry_run"

        return uuid

    def pause_injections(self):
        print("Pausing injections")
        self.pause_lock.acquire(blocking=True)
        print("Paused injections")

    def resume_injections(self):
        try:
            self.pause_lock.release()
            print("Resumed injections")
        except RuntimeError:
            self.logger.warning("Tried to resume an unlocked pause_lock!")

    def stop_injections(self, blocking):
        print("Stopping the thread!")
        self.run = False
        if blocking:
            self.run_thread.join()
            print("Stopped thread")

    def update_file(self):
        if self.dataset is not None and len(self.frbs) > 0:
            print("Writing updated FRB array to disk")
            self.dataset.write_direct(self.frbs)  # write to h5 file.
            self.dataset.flush()
        else:
            print("update_file -- Nothing to update.")

    def get_injection_status(self):

        status_dict = {'n_total':len(self.frbs),
                       'n_injected':np.count_nonzero(self.frbs['injected']),
                       'n_to_be_injected': np.count_nonzero(np.logical_and(self.frbs['to_inject'],
                                                                           np.logical_not(self.frbs['injected']))),
                       'current_index':self.current_idx}

        return status_dict


if __name__ == "__main__":

    import h5py

    logging.basicConfig(
        filename="injection_handler_test_{}.log".format(dt.utcnow()),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        level=logging.DEBUG,
    )
    
    with h5py.File("snr_test_schedule.h5","r+") as fh:
        injection_format = fh["injection_format"]["frb"]
        
        injection_format = injection_format[injection_format["to_inject"]]

        logging.info("Starting handler")

        handler = InjectionHandler(
            1064,
            injection_format,
            "snr-test_12_05_2024_1",
            "http://cfdn7.chime:8220",
            "/generate-pulse",
            0.,
            60.*5.,
            dry_run=False,
            dm_spacing=False
        )
        
        logging.info("Stopping handler")
        handler.stop_injections(blocking=True)
        logging.info("Handler stopped")
        
