from ._activation import _ActivationMixin
from ._base import _CheckMKBase
from ._discovery import _DiscoveryMixin
from ._folders import _FoldersMixin
from ._hosts import _HostsMixin


class CheckMKClient(_HostsMixin, _FoldersMixin, _DiscoveryMixin, _ActivationMixin, _CheckMKBase):
    """CheckMK REST API client (hosts, folders, discovery, activation)."""
