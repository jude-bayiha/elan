"""Comparer les débits sur un serveur local, sans connexion à Internet."""
import os
import subprocess
from threading import Thread

from .test_engine import ROOT, server_for_test

if __name__ == "__main__":
    with server_for_test() as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            print("Simulation locale avec une limite de 1 Mio/s par connexion.", flush=True)
            url = f"http://127.0.0.1:{server.server_port}/limited"
            env = dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
            raise SystemExit(subprocess.call([ROOT / "elan", "--comparer", url], env=env))
        finally:
            server.shutdown()
            thread.join()
