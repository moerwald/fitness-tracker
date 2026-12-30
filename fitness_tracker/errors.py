class ApiError(Exception):
    """An error for the user. The message is shown in the page, so it is German."""

    def __init__(self, message: str, status: int = 422, **extra: object):
        self.status = status
        self.body = {"message": message, **extra}
