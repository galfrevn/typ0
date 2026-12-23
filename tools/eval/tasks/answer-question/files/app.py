from config import load_timeout
from settings import with_defaults

MAX_TIMEOUT_MS = 6000


def timeout(env=None):
    env = {} if env is None else env
    value = load_timeout(with_defaults(env))
    return min(value, MAX_TIMEOUT_MS)
