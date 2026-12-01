from ..core import db

class Agent:
    name = "base"
    def run(self, conn):
        raise NotImplementedError
