from ..core import db

class Agent:
    interval_min = 0
    name = "base"
    def run(self, conn):
        raise NotImplementedError
