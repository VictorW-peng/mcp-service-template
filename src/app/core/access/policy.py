import inspect
from dataclasses import dataclass

from .models import AuthorizationPolicy, nonblank


@dataclass(frozen=True, slots=True)
class ToolAccessPolicy:
    required_scopes: tuple[str, ...] = ()
    authorize: AuthorizationPolicy | None = None
    confirmation_required: bool | None = None
    operation_id_required: bool = False

    def __post_init__(self):
        scopes = self.required_scopes
        if (
            not isinstance(scopes, tuple)
            or not all(map(nonblank, scopes))
            or len(set(scopes)) != len(scopes)
        ):
            raise ValueError("expected unique nonblank required_scopes")
        if not scopes and self.authorize is None:
            raise ValueError("access requires scopes or authorize")
        if self.authorize is not None:
            try:
                inspect.signature(self.authorize.authorize).bind(None)
            except (TypeError, ValueError, AttributeError):
                raise ValueError("expected authorize(context)") from None
        if type(self.operation_id_required) is not bool or (
            self.confirmation_required is not None and type(self.confirmation_required) is not bool
        ):
            raise ValueError("invalid access switches")


def validate_access(access, metadata):
    if access is not None and not isinstance(access, ToolAccessPolicy):
        raise ValueError("expected ToolAccessPolicy")
    if metadata.read_only:
        if access and (access.confirmation_required or access.operation_id_required):
            raise ValueError("read-only tools cannot require operations or confirmation")
    elif (
        access is None
        or access.authorize is None
        or not access.operation_id_required
        or access.confirmation_required is None
        or (metadata.destructive and not access.confirmation_required)
    ):
        raise ValueError(
            "write access requires authorization, operation ID and explicit confirmation policy"
        )
