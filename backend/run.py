from .core import db
from .orchestrator import run_cycle
from .export import export_state

if __name__ == "__main__":
    conn = db.connect()
    run_cycle(conn)
    export_state(conn)
    print("APS cycle OK")
