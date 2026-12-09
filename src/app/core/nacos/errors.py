"""Registration failure categories shared by logs, readiness and tests."""


class NacosRegistrationError(RuntimeError):
    """Base class for a classified Nacos registration failure."""

    category = "nacos-error"

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(f"[{self.category}] {message}")


class NacosConfigError(NacosRegistrationError):
    category = "nacos-config"


class NacosAuthError(NacosRegistrationError):
    category = "nacos-auth"


class NacosUnavailableError(NacosRegistrationError):
    category = "nacos-unavailable"


class NacosConflictError(NacosRegistrationError):
    category = "nacos-conflict"


class NacosInvalidError(NacosRegistrationError):
    category = "nacos-invalid"
