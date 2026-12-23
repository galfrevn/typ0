DEFAULTS = {"APP_TIMEOUT_MS": "5000", "APP_RETRIES": "2"}


def with_defaults(env):
    merged = dict(DEFAULTS)
    merged.update(env)
    return merged
