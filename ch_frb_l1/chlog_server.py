from __future__ import print_function
import threading


class ChLogServer(threading.Thread):
    def __init__(self, addr="127.0.0.1", port=None, context=None):
        super(ChLogServer, self).__init__()
        # I'm a demon thread! Muahahaha
        self.daemon = True

        if context is None:
            self.context = zmq.Context()
        else:
            self.context = context

        self.socket = self.context.socket(zmq.SUB)
        # self.socket.set(zmq.SUBSCRIBE, '')
        self.socket.subscribe("")

        addr = "tcp://" + addr
        if port is None:
            addr += ":*"
            self.socket.bind(addr)
            addr = self.socket.get(zmq.LAST_ENDPOINT)
        else:
            addr += ":" + str(port)
            self.socket.bind(addr)
        print("Bound to", addr)
        self.address = addr

        self.start()

    def run(self):
        while True:
            parts = self.socket.recv_multipart()
            print("Received:", parts)
