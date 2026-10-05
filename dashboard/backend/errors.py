"""errors shared by the dexcom and tandem clients."""


class AuthError(ConnectionError):
    """the service rejected the username or password. retrying with the same
    credentials rarely succeeds and repeated attempts can lock the account, so
    callers stop retrying on this and only on this."""


# after a rejected sign-in mid-session the saved password is tried again only
# after these waits, then never: enough to ride out a temporary lock or a
# firewall hiccup, too few to lock an account whose password really changed
AUTH_RETRY_DELAYS = (30 * 60, 2 * 3600)
