"""Client for the Atrium model gateway."""

from .api import AtriumClient, GatewayError
from .sessions import ManagedSession
from .raw_session import RawSession

__version__ = "0.5.1"
