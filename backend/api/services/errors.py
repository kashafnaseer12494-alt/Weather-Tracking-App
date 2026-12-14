class ServiceError(Exception):
    """A third-party service (routing, weather, geocoding) failed or returned nothing usable.

    `status` is the HTTP status the API should answer with. The message is shown to users,
    so it must never contain API keys, URLs or raw upstream error text.
    """

    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status
