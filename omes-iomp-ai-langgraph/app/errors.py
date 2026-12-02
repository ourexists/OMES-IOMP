class BusinessError(Exception):
    def __init__(self, message: str, code: int = 500):
        super().__init__(message)
        self.code = code
