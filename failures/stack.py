"""One running Ballast: its containers, its doors and its topics. Everything here acts from the outside."""

import json
import os
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


class Failed(Exception):
    """An assertion that did not hold, or something that never came."""


def docker(*args: str, stdin: str | None = None, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(["docker", *args], cwd=ROOT, env=os.environ | (env or {}), input=stdin, capture_output=True, text=True, timeout=180)
    if done.returncode:
        raise Failed(f"docker {' '.join(args[:4])}: {done.stderr.strip()[-400:]}")
    return done.stdout.strip()


def until(what: str, condition, patience_s: float = 60, pause_s: float = 0.2):
    """Asks until the answer is true, and returns it."""
    deadline = time.monotonic() + patience_s
    while True:
        answer = condition()
        if answer:
            return answer
        if time.monotonic() > deadline:
            raise Failed(f"waited {patience_s:.0f} s in vain: {what}")
        time.sleep(pause_s)


class Stack:
    def __init__(self, project: str, ports: str = ""):
        self.project, self.ports = project, ports
        self._probe: subprocess.Popen | None = None
        self._read: dict[str, list[dict]] = {}

    # Containers, by project and service

    def container(self, service: str, number: int = 1) -> str:
        labels = {"project": self.project, "service": service, "container-number": number, "oneoff": "False"}
        found = docker("ps", "-aq", *(f"--filter=label=com.docker.compose.{k}={v}" for k, v in labels.items())).split()
        if len(found) != 1:
            raise Failed(f"{len(found)} containers for {service} in {self.project}: is ./ballast up?")
        return found[0]

    def each(self, action: str, *services: str) -> None:
        """docker kill, stop, start, pause or unpause."""
        docker(action, *(self.container(s) for s in services))

    def state(self, service: str) -> str:
        return docker("inspect", "--format={{.State.Status}}", self.container(service))

    def compose(self, *args: str, services: tuple[str, ...], extra: tuple[str, ...] = (), env: dict[str, str] | None = None) -> str:
        files = ("compose.yaml", *(f"services/{s}/compose.yaml" for s in services), *extra)
        return docker("compose", "-p", self.project, "--project-directory", ".", *(f"-f={f}" for f in files), *args, env=env)

    def sql(self, database: str, statement: str) -> str:
        return docker("exec", "-i", self.container("postgres"), "psql", "-U", "postgres", "-d", database, "-qAt", "-v", "ON_ERROR_STOP=1", stdin=statement)

    def empty_database(self, service: str) -> None:
        """As infra/postgres makes it on the first start. The service must not be running."""
        self.sql("postgres", f"drop database {service} with (force);\ncreate database {service} owner {service};\nrevoke all on database {service} from public;")

    @contextmanager
    def holding(self, database: str, table: str):
        """Nobody can write to this table inside the block. Reading it is fine."""
        psql = ["docker", "exec", "-i", self.container("postgres"), "psql", "-U", "postgres", "-d", database, "-qAt"]
        with subprocess.Popen(psql, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as session:
            session.stdin.write(f"begin; lock table {table} in exclusive mode; select 'held';\n")
            session.stdin.flush()
            if session.stdout.readline().strip() != "held":
                raise Failed(f"could not hold {database}.{table}")
            yield
            session.stdin.close()  # psql ends, and with it the transaction and the lock

    # Doors

    def ask(self, path: str, body: dict | None = None):
        """GET, or POST with a body. The path starts with the two last digits of the port. None if nobody answers."""
        data = None if body is None else json.dumps(body).encode()
        try:
            with urlopen(Request(f"http://127.0.0.1:{self.ports}{path}", data, {"content-type": "application/json"}), timeout=5) as r:
                return json.load(r)
        except HTTPError as e:
            if body is not None:
                raise Failed(f"{path} refused: {e.code} {e.read().decode()[:200]}") from None
            return None
        except (URLError, ConnectionError, TimeoutError):
            return None

    def get(self, path: str):
        return until(f"an answer from port {self.ports}{path}", lambda: self.ask(path))

    # Topics

    def kafka(self, order: str, **arguments):
        if self._probe is None:
            client = docker("inspect", "--format={{.Config.Image}}", self.container("topics"))  # it has a Kafka client in it
            self._probe = subprocess.Popen(
                ["docker", "run", "--rm", "-i", "--memory=256m", f"--network={self.project}_default", f"--volume={ROOT}:/ballast:ro",
                 "--entrypoint=python", client, "/ballast/failures/probe.py"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)  # fmt: skip
        self._probe.stdin.write(json.dumps([order, arguments]) + "\n")
        self._probe.stdin.flush()
        line = self._probe.stdout.readline()
        answer = json.loads(line) if line else {"error": "the probe is gone"}
        if "error" in answer:
            raise Failed(f"{order} {arguments}: {answer['error']}")
        return answer["ok"]

    def topic(self, name: str) -> list[dict]:
        """Every message of a topic so far, in the order of each partition."""
        seen = self._read.setdefault(name, [])
        seen += self.kafka("read", topic=name)
        return seen

    def close(self) -> None:
        if self._probe:
            self._probe.stdin.close()  # it ends by itself, and --rm removes it
            self._probe.wait(30)
            self._probe = None


def open_ballast() -> Stack:
    return Stack(os.environ.get("BALLAST_PROJECT", "ballast"), os.environ.get("BALLAST_PORTS", "74"))
