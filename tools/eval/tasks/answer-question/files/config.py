DEFAULT_TIMEOUT_MS = 3000


def load_timeout(env):
    raw = env.get("APP_TIMEOUT_MS")
    if raw is None:
        return DEFAULT_TIMEOUT_MS
    value = int(raw)
    if value > 4000:
        return 4000
    return value
