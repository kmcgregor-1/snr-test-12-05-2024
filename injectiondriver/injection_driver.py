import requests
import h5py
import signal
import threading
import copy
import numpy as np
import logging

from time import sleep
from datetime import datetime as dt, timedelta as td
from pytz import UTC

from definitions import DEFAULT_INJ_DICT, INJ_DATE_FORMAT, FRB_DTYPE

from injection_handler import InjectionHandler

MIMIC_URL = "http://frb-vsop:8220/" # correct later
FRBMASTER_URL = "http://frb-vsop:8001/" # correct later

class InjectionDriver(object):
    def __init__(self, filename, num_beams,
                 mimic_url, frbmaster_url,
                 beam_start_wait_time, beam_stop_wait_time,
                 injection_wait_time, injection_future_time):

        self.filename = filename
        self.fh = h5py.File(self.filename, 'r+')
        
        self.num_beams = num_beams
        self.num_active_injection_beams = 0

        self.mimic_url = mimic_url
        self.frbmaster_url = frbmaster_url
        
        # setup an empty list for InjectionHandlers
        self.injection_handlers = []

        self.reset_beams() # clear all beam duplication

        self.update_injection_status_from_injectiondb()
        
        self.injection_beam_order = []
        self.make_random_beam_order()
        
        self.run = True
        self.run_thread = threading.Thread(self.run_loop)
        self.run_thread.start()

        self.update_thread = threading.Thread(self.update_loop)
        self.update_thread.start()

    def run_loop(self):

        while self.run:

            # update old beam nos
            old_beam_nos = [ih.beam_no for ih in self.injection_handlers if not ih.run]
            self.num_active_injection_beams = len(old_beam_nos)
            
            if self.num_active_injection_beams == 0 and not self.injection_beam_order:
                # nothing to do. Exit now
                self.injection_handlers=[]
                self.run = False
                return
            
            if self.num_active_injection_beams < self.num_beams and\
               self.injection_beam_order:
                
                # clean up the old injection handlers
                for i, ih in enumerate(self.injection_handlers):
                    if ih.beam_no in old_beam_nos:
                        self.injection_handlers.pop(i)

                # stop old beams
                for old_beam_no in old_beam_nos:
                    self.stop_beam(old_beam_no)
                    
                sleep(self.beam_stop_wait_time)

                # get new beams limited by num_beams and remaining beams
                num_new_beams = self.num_beams - self.num_active_injection_beams
                num_new_beams = min(num_new_beams, len(self.injection_beam_order))
                
                new_beam_nos = self.injection_beam_order[0:num_new_beams]

                for new_beam_no in new_beam_nos:
                    self.start_beam(new_beam_no)

                sleep(self.beam_start_wait_time)

                for new_beam_no in new_beam_nos:
                    self.add_new_injection_handler(new_beam_no)
                    self.injection_beam_order.remove(new_beam_no) # remove that beam_no from the list
        
            sleep(10) # wait for 5 seconds

    def update_loop(self):
        return 0

    
    def update_active_injection_beams(self):
        self.num_active_injection_beams = len([1 for ih in self.injection_handlers if ih.run])

        
    def reset_beams(self):
        """
        Stop duplication on all beams
        """
        all_beams = list(range(0,256))
        all_beams.extend(list(range(1000,1256)))
        all_beams.extend(list(range(2000,2256)))
        all_beams.extend(list(range(3000,3256)))

        for beam in all_beams:
            self.stop_beam(beam)
        
        return 0

    
    def start_beam(self, beam_no):
        """
        Start beam duplication for beam_no
        """
        r = requests.post(self.mimic_url+'/start-fork/{:d}'.format(beam_no))
        return r.status_code


    def stop_beam(self, beam_no)
        """
        Stop beam duplication for beam_no
        """
        # http://localhost:8221/start-fork/1064
        r = requests.post(self.mimic_url+'/stop-fork/{:d}'.format(beam_no))
        return r.status_code

    
    def update_injection_status_from_injectiondb(self):
        """
        Updates the injected_flags in the injection file from the injection database.
        """
        r = requests.get(self.frbmaster_url+'/v2/mimic/injection/program/{}'.format(self.filename))
        injections = r.json()['injections']

        injection_ids = [inj['injection_program_id'] for inj in injections]
        beams = [inj['beams'][0] for inj in injections]

        for i in range(len(injection_ids)):
            try:
                injection_id = int(injection_ids[i])
                self.update_frb_injection_in_file(beams[i], injection_id)
            except ValueError:
                self.logger.warning("Could not convert injection ID {} to int".format(injection_ids[i]))

        self.fh.flush()

    def update_frb_injection_in_file(beam_no, injection_id):
        try:
            self.fh['injection_frbs_by_beam']["{:04d}".format(beam_no)][injection_id]['injected']=True
        except IndexError as e:
            self.logger.warning('Injection ID {} not found in beam {}. Cannot update injection flag'.format(injection_id, beam_no))


    def read_frbs_for_beam(beam_no):
        return self.fh['injection_frbs_by_beam']["{:04d}".format(beam_no)]


    def make_random_beam_order(self):
        """
        Makes a list of randomized beam order for injection
        """
        
        
        
        
        
        return 
    
    def receiver_status(self):
        """
        Get a status of all the beams that the receiver node is receiving.
        """
        return 0

    def stop_injection_handlers(self):
        for ih in self.injection_handlers:
            ih.stop_injections()
        
